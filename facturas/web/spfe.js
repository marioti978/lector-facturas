'use strict';
let d = null;
const RECHAZOS = { '01': 'Rechazo comercial', '02': 'Consumo particular o no afectado a la actividad' };

function enDias(fecha, dias) {
  const f = new Date(fecha + 'T12:00:00');
  f.setDate(f.getDate() + dias);
  return elDia(f);
}

function pintar() {
  $('negocio').textContent = `${d.negocio}: facturas recibidas por la SPFE`;
  const avisos = [];
  if (!d.desbloqueado) avisos.push('Para hablar con la SPFE, desbloquea antes el certificado en «Emitir».');
  if (d.entorno !== 'produccion') avisos.push('Estás en el entorno de pruebas de la AEAT.');
  if (d.ultima) avisos.push(`Última consulta: ${momento(d.ultima)} (la AEAT admite una por hora).`);
  $('estado').textContent = avisos.join(' ');
  for (const b of ['consultar', 'descargar']) $(b).disabled = !d.desbloqueado;
  $('descargar').hidden = !d.facturas.some(x => !x.fichero);
  if (!d.facturas.length) return $('recibidas').replaceChildren(nodo('p', 'Todavía no ha llegado ninguna: consulta la SPFE.'));
  const t = nodo('table'), cab = nodo('tr'), b = nodo('tbody');
  cab.append(...['Fecha', 'Proveedor (NIF)', 'Número', 'En «Facturas»', 'Estado', ''].map(x => nodo('th', x)));
  for (const f of d.facturas) {
    const tr = nodo('tr'), acc = nodo('td', undefined, 'acciones');
    if (d.desbloqueado) {
      if (!f.estado) {
        const p = nodo('button', 'Pagada', 'usar'), r = nodo('button', 'Rechazar', 'usar');
        p.type = r.type = 'button';
        p.onclick = () => abrir(tr, f, 'pagada');
        r.onclick = () => abrir(tr, f, 'rechazada');
        acc.append(p, ' ', r);
      } else {
        const x = nodo('button', `Deshacer «${f.estado}»`, 'usar');
        x.type = 'button';
        x.onclick = () => comunicar(f, { que: 'no ' + f.estado });
        acc.append(x);
      }
    }
    const u = f.ultimo && !f.ultimo.bien && f.ultimo.texto ? ` (lo último falló: ${f.ultimo.texto})` : '';
    tr.append(nodo('td', fecha(f.fecha)), nodo('td', f.nif), nodo('td', f.numserie), nodo('td', f.fichero ? 'Descargada' : 'Sin descargar'), nodo('td', (f.estado || 'aceptada') + u), acc);
    b.append(tr);
  }
  t.append(nodo('thead'), b);
  t.tHead.append(cab);
  $('recibidas').replaceChildren(t);
}

// pago: fecha del pago y vencimiento del plazo (obligatorio; 30 días desde la factura si no se pactó otro, Ley 3/2004); rechazo: motivo
function abrir(tr, f, que) {
  if (tr.nextElementSibling && tr.nextElementSibling.classList.contains('comunicar')) tr.nextElementSibling.remove();
  const fila = nodo('tr', undefined, 'comunicar'), td = nodo('td');
  td.colSpan = 6;
  const cuando = nodo('input');
  cuando.type = 'date';
  cuando.value = elDia();
  cuando.setAttribute('aria-label', que === 'pagada' ? 'Fecha del pago' : 'Fecha del rechazo');
  const partes = [nodo('span', que === 'pagada' ? 'Pagada el ' : 'Rechazada el '), cuando, ' '];
  let extra;
  if (que === 'pagada') {
    extra = nodo('input');
    extra.type = 'date';
    extra.value = enDias(f.fecha, 30);
    extra.setAttribute('aria-label', 'Vencimiento del plazo de pago');
    partes.push(nodo('span', 'con vencimiento el '), extra, ' ');
  } else {
    extra = nodo('select');
    extra.setAttribute('aria-label', 'Motivo del rechazo');
    extra.append(...Object.entries(RECHAZOS).map(([k, v]) => { const o = nodo('option', v); o.value = k; return o; }));
    partes.push(extra, ' ');
  }
  const ok = nodo('button', 'Comunicarlo a la SPFE', 'usar');
  ok.type = 'button';
  ok.onclick = () => comunicar(f, { que, cuando: cuando.value, ...(que === 'pagada' ? { vencimiento: extra.value } : { motivo: extra.value }) });
  td.append(...partes, ok);
  fila.append(td);
  tr.after(fila);
}

async function hacer(ruta, cuerpo, hecho) {
  try {
    const r = await pedir('spfe/' + ruta, cuerpo);
    if (!r.ok) return avisar(r.error);
    d = r;
    pintar();
    avisar(hecho(r.respuesta || {}));
  } catch (e) {
    avisar(e.message);
  }
}

function comunicar(f, cuerpo) {
  hacer('comunicar', { nif: f.nif, numserie: f.numserie, fecha: f.fecha, ...cuerpo },
    r => r.bien ? 'La SPFE lo ha aceptado.' : `La SPFE no lo ha aceptado: ${r.texto || 'mira la fila de la factura.'}`);
}

$('consulta').addEventListener('submit', e => {
  e.preventDefault();
  hacer('consultar', { desde: $('consulta').desde.value, hasta: $('consulta').hasta.value },
    r => `La SPFE tiene ${r.encontradas} facturas a tu nombre en esas fechas; nuevas: ${r.nuevas}.`);
});
$('descargar').onclick = () => hacer('descargar', {}, r => r.ficheros && r.ficheros.length ? `Descargadas ${r.ficheros.length}: ya están en «Facturas».` : 'No quedaba ninguna por descargar.');

(async () => {
  const hoy = elDia();
  $('consulta').hasta.value = hoy;
  $('consulta').desde.value = enDias(hoy, -31);
  try {
    d = await pedir('spfe');
    pintar();
  } catch (e) {
    avisar(e.message);
  }
})();
