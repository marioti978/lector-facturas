'use strict';
let d = null;

function pintar() {
  $('titulo').textContent = d.titulo;
  $('estado').replaceChildren(d.suscrita ? `Versión ${d.version}, suscrita el ${d.suscrita.fecha} en ${d.suscrita.lugar}.`
    : nodo('mark', `Versión ${d.version}: BORRADOR, sin suscribir. Mientras no se suscriba, el programa solo emite en el entorno de pruebas de la AEAT.`));
  $('apartados').replaceChildren(...d.apartados.flatMap(([n, titulo, texto]) => [nodo('dt', `${n}) ${titulo}`), nodo('dd', texto)]));
  // los datos de quien fabrica el programa y la firma no se escriben aquí: son del programa, no de cada negocio
  $('cambios-lista').replaceChildren(...d.cambios.flatMap(v => {
    const ul = nodo('ul');
    ul.append(...v.cambios.map(c => nodo('li', c)));
    return [nodo('h3', `Versión ${v.version}, del ${v.fecha.split('-').reverse().join('-')}`), ul];
  }));
  if (location.hash === '#cambios') $('cambios').scrollIntoView();
  $('falta').replaceChildren(...d.falta.map(x => { const li = nodo('li'); li.append(nodo('mark', `Falta ${x}: lo pone quien fabrica el programa.`)); return li; }));
}

(async () => {
  try {
    d = await pedir('declaracion');
    pintar();
  } catch (e) {
    avisar(e.message);
  }
})();
