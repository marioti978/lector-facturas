'use strict';
let d = null;
// los libros que manda el servidor (`sii.LIBROS`): cómo se dice un registro y cómo varios
const LIBRO = { E: ['Emitida', 'Emitidas'], R: ['Recibida', 'Recibidas'], C: ['Cobro', 'Cobros'], P: ['Pago', 'Pagos'],
  B: ['Bien de inversión', 'Bienes de inversión'] };
const libro = (clave, varios) => (LIBRO[clave] || [clave, clave])[varios ? 1 : 0];
const QUE = { A0: 'Alta', A1: 'Modificación', baja: 'Baja' };

function tabla(columnas, filas) {
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...columnas.map(x => nodo('th', x)));
  for (const f of filas) {
    const tr = nodo('tr');
    tr.append(...f.map(x => nodo('td', x, / €$/.test(x) ? 'num' : undefined)));
    b.append(tr);
  }
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  return t;
}

function pintar() {
  $('negocio').textContent = `${d.negocio}: SII`;
  const s = $('año');
  if (!s.options.length) s.append(...d.años.map(a => { const o = nodo('option', String(a)); o.value = a; return o; }));
  s.value = d.año;
  const estado = [];
  if (!d.desde) estado.push(`En ${d.año} no se lleva el SII: se elige en «Trimestre» > «Datos del año».`);
  else {
    estado.push(`Desde ${d.desde} de ${d.año}. Al día: ${d.al_dia}. Por mandar: ${d.pendientes.length}.`);
    if (!d.desbloqueado) estado.push('Para enviar, desbloquea antes el certificado en «Emitir».');
    if (d.entorno !== 'produccion') estado.push('Entorno de pruebas de la AEAT.');
  }
  $('estado').textContent = estado.join(' ');
  $('enviar').disabled = !d.desbloqueado || !d.pendientes.length;
  $('avisos-sii').replaceChildren(...d.avisos.map(a => avisoLi(a, 'antes')));
  const hoy = elDia();
  $('pendientes').replaceChildren(d.pendientes.length
    ? tabla(['', 'Libro', 'Fecha', 'Número', 'Quién', 'Total', 'Plazo'], d.pendientes.map(r => [QUE[r.accion], libro(r.libro), fecha(r.fecha), r.numero,
      r.nombre, r.total === null ? '' : `${euros(r.total)} €`, r.plazo ? fecha(r.plazo) + (r.plazo < hoy ? ' (fuera de plazo)' : '') : '']))
    : nodo('p', d.desde ? 'No hay nada que mandar: la AEAT tiene lo mismo que el programa.' : ''));
  $('respuestas').replaceChildren(d.respuestas.length
    ? tabla(['Cuándo', '', 'Libro', 'Número', 'Respuesta'], d.respuestas.map(r => [momento(r.cuando), QUE[r.accion], libro(r.libro), r.numero,
      [r.estado, r.codigo, r.texto].filter(Boolean).join(' ')]))
    : nodo('p', 'Todavía no se ha mandado nada.'));
}

async function cargar(año) {
  try {
    d = await pedir('sii' + (año ? `/${año}` : ''));
    pintar();
  } catch (e) {
    avisar(e.message);
  }
}

$('año').onchange = () => cargar($('año').value);
$('enviar').onclick = async () => {
  const b = $('enviar');
  b.disabled = true;
  try {
    const r = await pedir('sii/enviar', { año: d.año });
    if (!r.ok) return avisar(r.error);
    d = r;
    pintar();
    avisar(r.hecho.map(h => `${libro(h.libro, true)}, ${QUE[h.accion].toLowerCase()}: ${h.enviados}, ${h.estado || h.error}`).join('. ') || 'Nada que mandar.');
  } catch (e) {
    avisar(e.message);
  } finally {
    b.disabled = !d.desbloqueado || !d.pendientes.length;
  }
};
cargar();
