'use strict';
const NOMBRES = { 100: 'renta', 102: 'segundo pago de la renta', 202: 'pago fraccionado de Sociedades', 200: 'Impuesto sobre Sociedades', 303: 'IVA', 309: 'IVA de compras que llegan sin él', 130: 'IRPF', 131: 'IRPF, módulos', 349: 'operaciones con la UE', 369: 'IVA de otros países de la UE', 111: 'retenciones', 115: 'alquiler', 390: 'resumen del IVA', 190: 'retenciones del año', 180: 'alquileres del año', 347: 'operaciones con terceros', 184: 'lo ganado y lo de cada uno' };
const FINAL = { 303: '71', 309: '24', 130: '19', 111: '30', 115: '05', 369: 'total' };  // la casilla del resultado de cada modelo
// Los días que faltan se cuentan desde el día del programa (`hoy`, el de los plazos que da) o, si no lo dice, desde el de aquí; no desde
// el de Greenwich, que de madrugada todavía es ayer y decía «quedan 1 días» el mismo día del plazo
let HOY = '';
const deAqui = () => { const h = new Date(); return `${h.getFullYear()}-${String(h.getMonth() + 1).padStart(2, '0')}-${String(h.getDate()).padStart(2, '0')}`; };
const dias = s => Math.round((Date.parse(s) - Date.parse(HOY || deAqui())) / 86400000);

let soloVer = false, LLANO = false;

// Lo que tiene su propio plazo (190, 347, 369…) se marca como presentado desde aquí; lo del trimestre, en su pantalla
function marcador(texto, año, claves, si) {
  const b = nodo('button', texto, 'usar');
  b.type = 'button';
  const marcar = async (b, suyo = {}) => {
    b.disabled = true;
    try {
      const r = await pedir('presentado', { año, claves, si, ...suyo });
      if (r.error) throw new Error(r.error);
      b.disabled = false;
      if (r.pregunta) return preguntarAntes(b, r.pregunta, caja => b.closest('li').append(caja), marcar);
      pintarResto(r);
      // arriba también cambia lo próximo, en «paso a paso», o cuántas cosas quedan
      await ($('paso').hidden ? contar() : pintarPasos());
      avisar(si ? 'Marcado como presentado.' : 'Marca quitada.');
    } catch (e) {
      avisar(e.message);
      b.disabled = false;
    }
  };
  b.onclick = () => marcar(b);
  return b;
}

function vencido(v) {  // lo que ya venció y no consta como presentado: lo primero
  const li = nodo('li'), ul = nodo('ul', undefined, 'avisos-plazo'), p = nodo('p'), a = nodo('a', v.aparte.length ? 'Verlo' : v.varios ? 'Verlos y marcarlos' : 'Verlo y marcarlo');
  a.href = v.enlace;
  ul.append(avisoLi((LLANO && v.llano) || v.texto, 'antes', 'Vencido'));
  if (v.aparte.length && !soloVer) p.append(marcador(v.aparte.length === 1 ? 'Marcar como presentado' : 'Marcar como presentados', v.año, v.aparte, true), ' · ');
  if (v.venir) {
    const otro = nodo('a', `${v.varios ? 'Los presentó' : 'Lo presentó'} otro programa o la gestoría`);
    otro.href = '/venir';
    p.append(otro, ' · ');
  }
  p.append(a);
  li.append(ul, p);
  return li;
}

const nombreIcs = negocio => `Plazos de ${(negocio || 'tu negocio').replace(/[\\/:*?"<>|]/g, ' ')}.ics`;

function pintarPlazos(d) {
  const porDia = [...d.plazos.map(p => [p.fecha, plazo(p)]), ...(d.mercantiles || []).map(x => [x.fecha, mercantil(x)])].sort(([a], [b]) => (a < b ? -1 : a > b ? 1 : 0));
  const lista = [...(d.vencidos || []).map(vencido), ...porDia.map(([, li]) => li)];
  $('plazos').replaceChildren(...(lista.length ? lista : [nodo('li', 'Nada en los próximos dos meses y medio.')]));
  // lo marcado aparte, para poder quitar una marca puesta por error: lo que ya venció no sale arriba
  const marcados = d.marcados || [], det = $('marcados');
  det.hidden = !marcados.length;
  det.querySelector('summary').textContent = marcados.length === 1 ? 'Una cosa marcada como presentada' : `${marcados.length} cosas marcadas como presentadas`;
  det.querySelector('ul').replaceChildren(...marcados.map(m => {
    const li = nodo('li', `${m.texto}, marcado el ${fecha(m.cuando)}`);
    if (!soloVer) li.append(' · ', marcador('Quitar la marca', m.año, [m.clave], false));
    return li;
  }));
}

// Lo que queda de un plazo; con una semana o menos, resaltado: el último día solo cambiaba un «(hoy)» en gris
const loQueQueda = n => nodo('span', n === 0 ? '(vence hoy)' : n === 1 ? '(vence mañana)' : `(quedan ${n} días)`, n <= 3 ? 'prisa' : n <= 7 ? 'pronto' : 'tenue');

function mercantil(x) {  // lo que una sociedad hace con sus cuentas fuera de Hacienda: formularlas, aprobarlas, depositarlas y legalizar los libros
  const li = nodo('li'), p = nodo('p'), a = nodo('a', `${x.que} de ${x.año}`);
  a.href = x.enlace;
  p.append(nodo('b', `Hasta el ${fecha(x.fecha)} `), loQueQueda(dias(x.fecha)), ' — ', a);
  li.append(p);
  return li;
}

function plazo(p) {
  const li = nodo('li'), a = nodo('a', p.mes ? `${p.mes[0].toUpperCase()}${p.mes.slice(1)} de ${p.año}` : p.t ? `${p.t}.º trimestre de ${p.año}` : p.pago ? `${p.pago} de ${p.año}` : `Año ${p.año}`), quedan = dias(p.fecha);
  a.href = p.enlace;
  const cab = nodo('p');
  cab.append(nodo('b', `${p.modelos.length ? 'Hasta el' : 'El'} ${fecha(p.fecha)} `), loQueQueda(quedan), ' — ', a);
  li.append(cab);
  const ul = nodo('ul'), nombre = (de, m) => m === '303' && p.iva_del_año && de[m] ? 'IVA de todo el año' : de[m];
  for (const m of p.modelos) {
    const i = (p.importes.find(([n]) => n === m) || [])[1];
    const ue = m === '349' && p.operadores_349;  // el 349 no tiene importe: sale porque hay operaciones con empresas de la UE
    const texto = ue ? (ue === 1 ? 'una empresa de la UE' : `${ue} empresas de la UE`) : i === undefined ? p.falta || (p.sin_justificante?.includes(m) ? 'falta su justificante' : p.sin_retener?.includes(m) ? 'nada apuntado; si no se ha pagado nada con retención, no se presenta' : 'nada apuntado') : p.cuantos ? (i === 1 ? '1 declarado' : i ? `${i} declarados` : m === '347' ? 'nadie pasa de 3.005,06 €' : 'nadie apuntado') : i > 0 ? `${euros(i)} € a pagar`
      : i < 0 && (m === '130' || m === '131') ? 'nada que pagar'  // un pago a cuenta en negativo no lo devuelve nadie: se resta en los siguientes
      : i < 0 && m === '100' ? `${euros(-i)} € a devolver`
      : i < 0 ? `${euros(-i)} € a favor` : 'sale a cero';
    const entre = p.entre && (m === '130' || m === '131') ? (p.entre === 1 ? ', lo de uno' : `, entre los ${p.entre}`) : '';  // comunidad de bienes: cada uno presenta el suyo
    const li = nodo('li', LLANOS_DE[m] ? `${nombre(LLANOS_DE, m)} (${m}${entre}): ` : NOMBRES[m] ? `Modelo ${m} (${nombre(NOMBRES, m)}${entre}): ` : `Modelo ${m}: `);
    // con el 390 no se paga nada: «838,00 € a ingresar», con su fecha, parecía otro pago de lo que ya se pagó en los 303
    const cifra = m === '390' && i !== undefined ? `informativo, no se paga nada${i ? ` (el año suma ${i > 0 ? `${euros(i)} €` : `${euros(-i)} € a favor`})` : ''}`
      : m === '309' && p.declaraciones_309 > 1 ? `${texto}, en ${p.declaraciones_309} declaraciones`
      : (m === '100' || m === '102') && i ? `unos ${texto}${p.partes === 2 && m === '100' ? ` (el 60 % de ${euros(p.total)} €; lo demás, el 5 de noviembre)` : ''}` : texto;
    const casilla = !p.mes && p.t && FINAL[m] ? `${p.enlace}/${m}-${FINAL[m]}` : m === '390' && i !== undefined ? `/anual#${p.año}/86` : m === '100' || m === '102' ? p.enlace : '';
    if (casilla && (i !== undefined || m === '100') && !p.cuantos) {  // la cifra lleva a su casilla, abierta para ver de dónde sale
      const a = nodo('a', cifra);
      a.href = casilla;
      a.title = 'Ver de dónde sale';
      li.append(a);
    } else li.append(cifra);
    const clave = (p.aparte || {})[m];
    if (clave) {
      const hecho = p.hechos.includes(m);
      if (hecho) li.append(' · presentado');
      if (p.cambia !== undefined) {  // el 200 o un 202 que consta como presentado y ahora sería otra cosa (`sociedades.cambiados`)
        const a = nodo('a', `ahora saldrían ${euros(Math.abs(p.cambia))} € ${p.cambia < 0 ? 'a favor' : 'a pagar'}`);
        a.href = `${p.enlace}/impuesto`;
        li.append(' · ', a);
      }
      if (!soloVer) li.append(' · ', marcador(hecho ? 'Quitar la marca' : 'Marcar como presentado', p.año, [clave], !hecho));
      if (!hecho && p.faltan?.includes(m)) {
        const falta = nodo('small', 'Faltan datos para su fichero. '), a = nodo('a', 'Escribirlos');
        a.href = p.enlace;
        falta.append(a);
        li.append(falta);
      }
    }
    ul.append(li);
  }
  for (const c of p.cargos || []) {  // lo que ese día cobra Hacienda en la cuenta, sin que se presente nada
    ul.append(nodo('li', `${c.texto}: ${c.importe === null ? 'lo que haya calculado Hacienda' : `${euros(c.importe)} €`}, que cobra ${c.importe === null ? '' : 'Hacienda '}en tu cuenta. No hay que presentar nada.`));
  }
  li.append(ul);
  if (p.domiciliar) li.append(nodo('p', `Si domicilias el pago, hasta el ${fecha(p.domiciliar)}.`, 'tenue'));
  if (p.presentado && !(p.hechos || []).length) li.append(nodo('p', p.externo ? 'Presentado con otro programa: son las cifras de sus justificantes.' : 'Marcado como presentado.', 'tenue'));
  else if (!p.presentado && p.antes) {
    const ul = nodo('ul', undefined, 'avisos-plazo');
    ul.append(avisoLi(p.antes === 1 ? 'Una cosa impide presentarlo: mírala en el trimestre.' : `${p.antes} cosas que impiden presentarlo: míralas en el trimestre.`, 'antes'));
    li.append(ul);
  }
  return li;
}

function yaLoPresente(que, si = true) {  // en «paso a paso», lo que tiene su propio plazo se marca aquí y, si ha sido sin querer, se deshace
  const b = nodo('button', si ? 'Ya lo presenté' : 'Deshacer', 'usar');
  b.type = 'button';
  const marcar = async (b, suyo = {}) => {
    b.disabled = true;
    try {
      const r = await pedir('presentado', { ...que, si, ...suyo });
      if (r.error) throw new Error(r.error);
      b.disabled = false;
      if (r.pregunta) return preguntarAntes(b, r.pregunta, caja => b.closest('p, li').after(caja), marcar);
      await pintarPasos();
      if ($('resumen').classList.contains('todo')) pintarResto(r);
      if (!si) return avisar('Marca quitada.');
      const p = nodo('p', `${que.claves.length > 1 ? 'Marcados como presentados' : 'Marcado como presentado'}: ${seguidos(que.claves.map(c => `el ${c.split(' ')[0]}`))}. `, 'hecho');
      p.setAttribute('role', 'status');
      p.append(yaLoPresente(que, false));
      p.tabIndex = -1;
      $('paso').prepend(p);
      p.focus();  // también se ve si se ha marcado más abajo, y con el teclado se sigue desde aquí
    } catch (e) {
      avisar(e.message);
      b.disabled = false;
    }
  };
  b.onclick = () => marcar(b);
  return b;
}

// «Paso a paso» (el nivel de quien acaba de empezar): lo próximo con Hacienda en una cifra y una fecha, y lo que falta por orden.
// Lo demás del inicio (copias, entregar, el negocio) queda detrás de «Ver todo lo demás».
async function pintarPasos() {
  const d = await pedir('pasos'), caja = $('paso'), x = d.proximo, abierto = $('resumen').classList.contains('todo');
  esperan = d.pasos.filter(s => s.tipo !== 'preparar').length;
  $('negocio').textContent = d.negocio || 'Inicio';
  const gran = nodo('section', undefined, 'gran');
  gran.append(nodo('p', 'Lo próximo con Hacienda', 'sobre'));
  if (!x) gran.append(nodo('p', 'Nada que presentar en los próximos dos meses y medio.', 'cuanto'));
  else {
    const hay = x.con_cifras && (x.a_pagar || x.a_favor);
    gran.append(nodo('p', hay ? (x.a_pagar ? `Unos ${euros(x.a_pagar)} €` : `${euros(x.a_favor)} € a tu favor`) : `Hasta el ${x.dia}`, 'cuanto'));
    const p = nodo('p'), a = nodo('a', x.falta && !hay ? 'Ir allí' : 'Ver de dónde sale');
    a.href = x.enlace;
    const cuando = x.dias === 0 ? 'vence hoy' : x.dias === 1 ? 'vence mañana' : `quedan ${x.dias} días`, prisa = t => nodo('span', t, x.dias <= 3 ? 'prisa' : '');
    if (hay) p.append(x.a_pagar ? 'a pagar hasta el ' : 'y se presenta hasta el ', nodo('b', x.dia), ' (', prisa(cuando), '). ');
    else p.append(prisa(`${cuando[0].toUpperCase()}${cuando.slice(1)}.`), ' ');
    p.append(`${x.dicho} `);
    if (x.a_cero && !x.impiden) p.append(`De momento no sale nada que pagar${x.a_cero === 'igual' ? ', pero se presenta igual' : ''}. `);
    if (x.despues) p.append(x.a_pagar ? 'Y otros ' : x.despues.mismo ? 'Además, unos ' : 'Después, unos ', nodo('b', `${euros(x.despues.a_pagar)} €`), x.despues.mismo ? ' el mismo día. ' : ` hasta el ${x.despues.dia}. `);
    if (x.a_pagar && x.a_favor) p.append(`Además, ${euros(x.a_favor)} € de IVA quedan a tu favor. `);
    if (x.impiden) p.append(hay ? 'La cifra cambiará: todavía faltan cosas por arreglar. ' : 'Todavía no hay cifra: faltan cosas por arreglar. ');
    if (x.falta && !hay) p.append(`Todavía no hay cifra: ${x.falta}. `);
    if (x.domiciliar) p.append('Si quieres que lo cobren en tu cuenta (domiciliarlo), preséntalo hasta el ', nodo('b', x.domiciliar), '. ');
    if (x.cargos.length) p.append(`Además: ${x.cargos.map(c => c[0].toLowerCase() + c.slice(1)).join(' ')} `);
    p.append(a);
    if (x.marcar && !soloVer) p.append(' · ', yaLoPresente(x.marcar));  // lo que no va con su trimestre
    gran.append(p);
  }
  const lista = nodo('ol', undefined, 'pasos');
  lista.append(...d.pasos.map(s => {
    const li = nodo('li', undefined, s.ahora ? 'ahora' : s.tipo === 'preparar' && !s.boton ? 'luego' : '');
    li.append(nodo('b', s.titulo));
    if (s.detalle) li.append(nodo('span', s.detalle, s.grave ? 'grave' : ''));
    if (s.boton) {
      const a = nodo('a', s.boton, s.ahora ? 'boton' : 'usar');
      a.href = s.enlace;
      li.append(a);
    }
    if (s.otro && !soloVer) {
      const a = nodo('a', s.otro.texto, 'usar otro');
      a.href = s.otro.enlace;
      li.append(' ', a);
    }
    if (s.marcar && !soloVer) li.append(' ', yaLoPresente(s.marcar));  // algo vencido con su propio plazo
    return li;
  }));
  const falta = nodo('section');
  falta.append(nodo('h2', d.pasos.length ? 'Lo que te falta, por orden' : 'Todo está al día'), lista);
  if (d.para_saber.length) {
    const det = nodo('details', undefined, 'mas'), ul = nodo('ul');
    det.append(nodo('summary', d.para_saber.length === 1 ? 'Una cosa más, solo para que lo sepas' : `${d.para_saber.length} cosas más, solo para que las sepas`));
    ul.append(...d.para_saber.map((t, i) => { const li = nodo('li', t); li.append(...irAhi(d.para_saber_donde[i])); return li; }));
    det.append(ul);
    falta.append(det);
  }
  caja.replaceChildren(gran, falta);
  if (d.luego.length) {
    const luego = nodo('section'), ul = nodo('ul', undefined, 'luego');
    ul.append(...d.luego.map(t => nodo('li', t)));
    luego.append(nodo('h2', 'Más adelante'), ul);
    caja.append(luego);
  }
  const plazos = nodo('p', 'El programa solo te lo recuerda mientras está abierto. ', 'salida'), ics = nodo('a', 'Llevar los plazos a tu calendario'), como = nodo('a', 'cómo se hace');
  ics.href = '/api/plazos.ics';
  ics.download = nombreIcs(d.negocio);
  como.href = '/ayuda#plazos-al-calendario';
  plazos.append(ics, ' (', como, ').');
  caja.append(plazos);
  if (!soloVer && !d.pasos.some(s => s.otro)) {
    const de = nodo('p', d.venir ? '¿Antes lo llevaba una gestoría u otro programa? ' : '¿Tienes ventas o compras en otro programa o en un Excel? ', 'salida'), a = nodo('a', d.venir ? 'Trae lo que ya está hecho' : 'Tráelas');
    a.href = '/venir';
    de.append(a, '.');
    caja.append(de);
  }
  const salida = nodo('p', '¿Algo no se entiende? ', 'salida'), ayuda = nodo('a', 'Qué significa cada cosa'), todo = nodo('button', 'Ver todo lo demás (lo ya marcado como presentado, copias, entrega de los datos, nombre y NIF)', 'usar');
  ayuda.href = '/ayuda#palabras';
  todo.type = 'button';
  todo.onclick = async () => {  // también los plazos y lo marcado, para poder quitar una marca: salían sus títulos sin nada debajo
    $('resumen').classList.add('todo');
    todo.previousSibling.remove();  // su punto
    todo.remove();
    try { pintarResto(await pedir('resumen')); } catch (e) { avisar(e.message); }
  };
  const movil = nodo('button', 'Mandar facturas desde el móvil', 'usar');
  movil.type = 'button';
  movil.dataset.movil = '';
  const anadir = nodo('a', 'Añadir facturas');
  anadir.href = '/#anadir';
  salida.append(ayuda, ...(soloVer ? [] : [' · ', anadir, ' · ', movil]), ...(abierto ? [] : [' · ', todo]));
  caja.append(salida);
  caja.hidden = false;
  sinPendientes();
}

// Lo que toca presentar, lo que queda por mirar y lo marcado
function pintarResto(d) {
  HOY = d.hoy || '';
  pintarPlazos(d);
  $('nota').textContent = d.nota;
  $('de-otro').hidden = !d.venir || soloVer || d.vencidos.some(v => v.venir);  // si algo venció sin marcar, ya lo ofrece su aviso
  $('al-calendario').download = nombreIcs(d.negocio);
  pendientes = d.pendiente.length;
  toca = Boolean(d.vencidos?.length || d.mercantiles?.length) || d.plazos.some(p => !p.presentado && p.modelos.length);
  $('pendiente').replaceChildren(...d.pendiente.map(c => {
    const li = nodo('li'), a = nodo('a', (LLANO && c.llano) || c.dicho || `${c.n} ${c.texto}`);
    a.href = c.enlace;
    li.append(a);
    return li;
  }));
  sinPendientes();
}

// «Todo está al día» solo si de verdad no queda nada: salía al lado de tres trimestres vencidos, y de «5 para decidir»
let pendientes = null, toca = false, esperan = 0;  // las de esa lista (`null`: aún no se sabe), si hay algo que presentar, y cuántas esperan en «Para decidir» (en «paso a paso», arriba)
function sinPendientes() {
  if (pendientes !== 0) return;
  $('pendiente').replaceChildren(nodo('li', esperan ? `Nada más en las pantallas: ${$('paso').hidden ? 'lo que falta está en «Para decidir»' : 'lo que te falta está arriba, por orden'}.`
    : toca ? 'Nada más: solo lo que toca presentar.' : 'Nada: todo está al día.'));
}

let LLANOS_DE = {};  // en los niveles llanos, cada modelo con su nombre de todos los días y el número detrás
(async () => {
  try {
    const p = await perfil();
    soloVer = Boolean(p?.solo_ver);
    LLANO = LLANOS.includes(p?.nivel);
    LLANOS_DE = p?.modelos_llanos || {};
    if (p?.nivel === 'paso') return await pintarPasos();
    $('traer-libros').hidden = soloVer;
    const d = await pedir('resumen');
    $('negocio').textContent = d.negocio || 'Inicio';
    pintarResto(d);
  } catch (e) {
    avisar(e.message);
  }
})();

// El nombre y el NIF: un nombre mal escrito al empezar salía en todas las facturas, y solo se cambiaba desde un terminal
function pintarNegocio(r) {
  const f = $('quien-es');
  f.nombre.value = r.nombre;
  f.nif.value = r.nif;
  f.nif.readOnly = soloVer || r.emitido;  // con facturas emitidas va en los registros que se mandan a Hacienda, que no se pueden cambiar
  f.nombre.readOnly = f.querySelector('button').hidden = soloVer;
  recienPintado([f.nombre, f.nif]);
}
$('quien-es').onsubmit = async e => {
  e.preventDefault();
  const f = e.target;
  try {
    const r = await pedir('negocio', Object.fromEntries([f.nombre, f.nif].filter(i => i.value !== i.tenia).map(i => [i.name, i.value])));
    if (r.error) return avisar(r.error);
    pintarNegocio(r);
    $('negocio').textContent = r.nombre;
    avisar('Guardado. Vale para lo que hagas desde ahora: lo ya emitido se queda como estaba.');
  } catch (x) { avisar(x.message); }
};

// Copias: volver a una pide dos pulsaciones (la primera dice qué va a pasar). Salen las últimas; las demás, al pedirlas
function pintarCopias(lista, todas = false) {
  const vistas = todas ? lista : lista.slice(0, 8), quedan = lista.length - vistas.length;
  $('lista-copias').replaceChildren(...(lista.length ? vistas.map(c => {
    const li = nodo('li'), b = nodo('button', 'Volver a esta', 'usar');
    b.type = 'button';
    b.onclick = async () => {
      if (!b.dataset.seguro) {
        b.dataset.seguro = '1';
        b.textContent = 'Pulsa otra vez para volver a esta copia';
        return;
      }
      try {
        const r = await pedir('copias/volver', { id: c.id });
        if (r.error) return avisar(r.error);
        avisar('Hecho: los datos están como en esa copia. Recarga las otras pantallas que tengas abiertas.');
        pintarCopias(r.copias);
      } catch (e) {
        avisar(e.message);
      }
    };
    li.append(nodo('span', `${momento(c.cuando)}: ${c.motivo} `));
    if (!c.rota) li.append(b);
    return li;
  }) : [nodo('li', 'Todavía ninguna.')]));
  if (quedan) {
    const li = nodo('li'), b = nodo('button', quedan === 1 ? 'Ver la otra' : `Ver las otras ${quedan}`, 'usar');
    b.type = 'button';
    b.onclick = () => { pintarCopias(lista, true); $('lista-copias').children[vistas.length].querySelector('button')?.focus(); };
    li.append(b);
    $('lista-copias').append(li);
  }
}
$('copiar').onclick = async () => {
  try { pintarCopias((await pedir('copias/hacer', {})).copias); avisar('Copia hecha.'); } catch (e) { avisar(e.message); }
};
// hasta cuándo hay que guardar los datos y las entregas hechas (borrar un cliente es solo desde un terminal, en persona)
function pintarConservar(c) {
  $('plazo-conservar').textContent = c.hasta
    ? `El negocio tiene que guardar estos datos hasta el ${c.hasta.split('-').reverse().join('/')} (seis años desde el último asiento, art. 30 del Código de Comercio).`
    : 'Todavía no hay nada apuntado.';
  $('avisos-conservar').replaceChildren(...c.avisos.map(a => nodo('li', a)));
  const u = c.entregas.at(-1);
  $('entregas').textContent = u ? `Última entrega: ${momento(u.cuando)}, ${u.fichero}.` : '';
}
$('entregar').onclick = async () => {
  $('entregar').disabled = true;
  try {
    const r = await pedir('entregar', {});
    if (r.error) return avisar(r.error);
    pintarConservar(r);
    avisar(`Hecho: ${r.fichero} en ${r.carpeta} (${r.ficheros} ficheros).`);
  } catch (e) { avisar(e.message); } finally { $('entregar').disabled = false; }
};
fetch('/api/conservar').then(r => r.json()).then(pintarConservar).catch(() => {});
perfil().then(p => { soloVer = Boolean(p?.solo_ver); return pedir('negocio'); }).then(pintarNegocio).catch(() => {});
fetch('/api/copias').then(r => r.json()).then(d => pintarCopias(d.copias)).catch(() => {});


// Arriba del inicio, cuántas cosas esperan a una persona y un enlace a «Para decidir», donde salen una a una
async function contar() {
  try {
    const d = await (await fetch('/api/decidir')).json();
    if (!d.cosas) return;
    esperan = d.cosas.filter(c => c.tipo !== 'plazo' && c.gravedad !== 'ojo').length;
    sinPendientes();
    document.querySelector('.para-decidir')?.remove();
    if (!d.cosas.length) return;
    const a = nodo('a', `${d.cosas.length} para decidir${d.graves ? ` (${cuantos(d.graves, 'urgente')})` : ''} →`, 'para-decidir');
    a.href = '/decidir';
    $('resumen').prepend(a);
  } catch { /* sin ella, el inicio sigue igual */ }
}
perfil().then(p => { if (p?.nivel !== 'paso') contar(); });  // en «paso a paso», lo que espera sale ya como pasos
