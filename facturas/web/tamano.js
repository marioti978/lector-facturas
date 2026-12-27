// El tamaño de la letra y los botones, el elegido en «Tamaño» (al pie del menú; en la puerta y en la ayuda, arriba) o, sin elegir, según la pantalla, y el aspecto, claro u oscuro. Va antes
// que nada en todas las páginas (también en la puerta y en la ayuda), para que no se vean primero de otro tamaño o de otro color.

// Lo que se elige, y lo que hay que recordar de quien lo usa, va en una cookie y no en el almacén del navegador porque cada carpeta se abre en su puerto: el almacén es de cada uno, y lo elegido se
// perdía al volver a abrir. La cookie es la misma para todos.
const recordado = que => document.cookie.match(new RegExp(`(?:^|; )asiento-${que}=([\\w.-]+)`))?.[1] || '';
const recordar = (que, valor) => { document.cookie = `asiento-${que}=${valor}; path=/; max-age=${valor ? 31536000 : 0}; SameSite=Strict`; };

const TEMAS = { '': 'Como el sistema', claro: 'Claro', oscuro: 'Oscuro' };
function ponerTema(t) {
  if (t && TEMAS[t]) document.documentElement.dataset.tema = t;
  else delete document.documentElement.dataset.tema;
}
function guardarTema(t) {
  ponerTema(t);
  recordar('aspecto', t);
}
ponerTema(recordado('aspecto'));

const TAMANOS = { '': 'Según la pantalla', '0.9': 'Pequeño', 1: 'Normal', '1.15': 'Grande', '1.3': 'Muy grande', '1.5': 'Enorme' };
const hayTamano = CSS.supports('zoom', '1.15');
let tamano = 1, elegido = '';

// Sin elegir: en un monitor grande, a la distancia a la que se mira, los 14 px de siempre se quedan pequeños. Cuenta la pantalla y no la ventana:
// con dos ventanas a medias se está igual de lejos.
const segunPantalla = () => (screen.width >= 2500 ? 1.3 : screen.width >= 1900 ? 1.15 : 1);

function ponerTamano(cual) {
  elegido = TAMANOS[cual] ? String(cual) : '';
  tamano = !hayTamano ? 1 : elegido ? Number(elegido) : segunPantalla();
  const raiz = document.documentElement;
  raiz.style.zoom = tamano === 1 ? '' : tamano;
  raiz.style.setProperty('--tamano', tamano);  // `vh` y `vw` crecen con el tamaño y la ventana no: la hoja de estilos los divide
  // Los anchos de la hoja de estilos (`@media`) no cuentan el tamaño: se cambian con él, como hace el navegador con Ctrl y +. Así, con la
  // letra grande, un portátil se reparte como una pantalla más estrecha y nada se sale.
  for (const hoja of document.styleSheets) for (const regla of hoja.cssRules) {
    if (!(regla instanceof CSSMediaRule)) continue;
    regla.deFabrica ??= regla.media.mediaText;
    if (/\d(\.\d+)?px/.test(regla.deFabrica)) regla.media.mediaText = regla.deFabrica.replace(/(min-width: *)?([\d.]+)px/g,
      (_, desde = '', n) => `${desde}${(desde && tamano !== 1 ? n - 0.98 : n) * tamano}px`);  // entre «hasta 1050» y «desde 1051» no puede quedar un hueco
  }
}

function guardarTamano(cual) {
  ponerTamano(cual);
  recordar('tamano', elegido);
}
ponerTamano(recordado('tamano'));
addEventListener('resize', () => { if (!elegido && tamano !== segunPantalla()) ponerTamano(''); });  // la ventana, a otra pantalla

function selector(clase, titulo, opciones, valor, guardar) {
  const l = document.createElement('label'), s = document.createElement('select');
  l.className = clase;
  for (const [v, t] of opciones) s.append(new Option(t, v));
  s.value = valor;
  s.onchange = () => guardar(s.value);
  l.append(titulo, s);
  return l;
}
const selectorTema = () => selector('tema', 'Aspecto', Object.entries(TEMAS), document.documentElement.dataset.tema || '', guardarTema);
const selectorTamano = () => selector('tema tamano', 'Tamaño', Object.entries(TAMANOS).sort(([a], [b]) => a - b), elegido, guardarTamano);
// la puerta y la ayuda no tienen menú: van en su cabecera
document.addEventListener('DOMContentLoaded', () => {
  if (document.body.matches('.lanzador, .ayuda')) document.querySelector('body > header').append(selectorTema(), ...(hayTamano ? [selectorTamano()] : []));
});
