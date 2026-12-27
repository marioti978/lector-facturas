'use strict';
// Lo que propone el agente de IA del contable. Nada cambia hasta que aquí se acepta; al aceptar se hace lo mismo que en su pantalla.
const VISTAS = { pendiente: 'Por decidir', aceptada: 'Aceptadas', rechazada: 'Rechazadas', otras: 'Retiradas o caducadas' };
const AYUDA = {
  pendiente: ['Lo que propone el agente de IA. No cambia nada hasta que lo aceptas. Si lo rechazas, dile por qué: lo lee y aprende.', 'No hay nada por decidir.'],
  aceptada: ['Propuestas aceptadas. Para deshacer una, hazlo en su pantalla (Facturas o Banco), como cualquier otra decisión.', 'Todavía no has aceptado ninguna.'],
  rechazada: ['Propuestas rechazadas, con lo que dijiste.', 'No has rechazado ninguna.'],
  otras: ['Retiradas por el agente, o caducadas porque lo propuesto cambió antes de decidirlo.', 'Ninguna.'],
};
let todas = [], vista = 'pendiente', soloVer = false;

function boton(texto, hacer, clase = 'usar') {
  const b = nodo('button', texto, clase);
  b.type = 'button';
  b.onclick = hacer;
  return b;
}

function renglon(p) {
  const li = nodo('li');
  li.append(nodo('h2', p.que));
  li.append(detallePropuesta(p));
  const por = nodo('p', `Motivo del agente: ${p.motivo}`, 'motivo');
  li.append(por);
  li.append(nodo('p', `${p.quien}${p.conversacion ? ' · conversación ' + p.conversacion : ''} · ${momento(p.creada)}${p.decidida ? ` · decidida ${momento(p.decidida)}${p.decidida_por ? ' por ' + p.decidida_por.replace(/^persona:/, '') : ''}` : ''}`, 'tenue'));
  if (p.nota) li.append(nodo('p', `Nota: ${p.nota}`, 'tenue'));
  if (p.estado !== 'pendiente' || soloVer) return li;
  if (!p.sigue_igual) li.append(nodo('p', 'Lo propuesto ha cambiado desde entonces: al aceptarla quedará caducada sin hacer nada.', 'marca'));
  if (p.avisos && p.avisos.length) li.append(nodo('p', 'Antes de aceptar, mira: ' + p.avisos.map(t => t.replace(/\.$/, '')).join('; ') + '.', 'marca'));
  const caja = nodo('div', undefined, 'decidir'), nota = nodo('input');
  nota.placeholder = 'Por qué la rechazas (opcional)';
  nota.maxLength = 500;
  nota.value = notas[p.id] || '';
  nota.oninput = () => { notas[p.id] = nota.value; };
  const avisos = nodo('ul', undefined, 'avisos');
  caja.append(boton('Aceptar', () => decidir('aceptar', { id: p.id }, avisos), 'aceptar'), nota, boton('Rechazar', () => decidir('rechazar', { id: p.id, nota: nota.value })));
  li.append(caja, avisos);
  return li;
}

const notas = {};  // por qué se rechaza cada una, a medio escribir: al decidir otra se repinta la lista
let decidiendo = false;  // un doble clic no manda dos veces la misma decisión

async function decidir(que, cuerpo, avisos) {
  if (decidiendo) return;
  decidiendo = true;
  try {
    const r = await pedir('propuestas/' + que, cuerpo);
    if (r.avisos) {  // hay algo que mirar: se enseña y se pide confirmarlo
      avisos.replaceChildren(...r.avisos.map(t => nodo('li', t)));
      const li = nodo('li');
      li.append(boton('Aceptarla igualmente', () => decidir('aceptar', { ...cuerpo, con_avisos: true }, avisos)));
      avisos.append(li);
      return;
    }
    if (r.error) avisar(r.error);
    else avisar(que === 'aceptar' ? 'Hecho.' : 'Rechazada.');
    await cargar();
  } catch (e) {
    avisar(e.message);
  } finally {
    decidiendo = false;
  }
}

function pintar() {
  const de = k => todas.filter(p => k === 'otras' ? ['retirada', 'caducada'].includes(p.estado) : p.estado === k);
  $('estados').replaceChildren(...Object.entries(VISTAS).map(([k, nombre]) => {
    const b = boton(`${nombre} (${de(k).length})`, () => { vista = k; pintar(); }, '');
    b.setAttribute('aria-current', k === vista);
    return b;
  }));
  const estas = de(vista);
  $('ayuda').textContent = todas.length ? AYUDA[vista][estas.length ? 0 : 1] : 'Aquí sale lo que propone el agente de IA del despacho, si hay uno conectado, y no cambia nada hasta que lo aceptas. De este cliente aún no ha propuesto nada. ';
  if (!todas.length) {  // «No hay nada por decidir», sin más, no decía qué es esta pantalla a quien no tiene ninguno
    const a = nodo('a', 'Cómo se conecta uno');
    a.href = '/ayuda#despacho';
    $('ayuda').append(a);
  }
  $('lista-propuestas').replaceChildren(...estas.map(renglon));
}

async function cargar() {
  const d = await pedir('propuestas');
  $('negocio').textContent = d.negocio ? `Propuestas · ${d.negocio}` : 'Propuestas';
  soloVer = d.solo_ver;
  $('quien').textContent = !d.persona ? '' : soloVer ? `Entras como ${d.persona}, solo para consultar: no puedes aceptar ni rechazar.` : `Decides como ${d.persona}.`;
  todas = d.propuestas;
  pintar();
}

cargar().catch(e => avisar(e.message));
