'use strict';
// El cifrado de «desde el móvil» (`facturas/movil.py`, que hace lo mismo en el otro lado). La página va por HTTP dentro de la red local,
// y ahí el navegador no deja usar su cifrado propio (crypto.subtle solo existe con HTTPS): por eso SHA-256 y HMAC están escritos aquí.
// La clave viaja en el QR, detrás de «#», que el navegador no manda por la red. Con ella cada mensaje va en un sobre:
//   16 bytes al azar · lo cifrado · sello de 32 bytes
// Lo cifrado es el mensaje XOR un chorro de HMAC-SHA256(clave de cifrar, azar · contador); el sello, HMAC-SHA256(clave de firmar,
// contexto · 0 · azar · lo cifrado). Sin el sello bueno no se abre nada. No es TLS: protege de quien escucha la wifi, no de quien
// pudiera cambiar la página por el camino.
const PRIMOS = (() => { const p = []; for (let n = 2; p.length < 64; n++) if (p.every(q => n % q)) p.push(n); return p; })();
const parteDecimal = x => ((x - Math.floor(x)) * 4294967296) >>> 0;
const K256 = Uint32Array.from(PRIMOS, p => parteDecimal(Math.cbrt(p))), H0 = Uint32Array.from(PRIMOS.slice(0, 8), p => parteDecimal(Math.sqrt(p)));
const W = new Uint32Array(64);

function comprimir(h, m, o) {
  for (let i = 0; i < 16; i++) W[i] = (m[o + 4 * i] << 24 | m[o + 4 * i + 1] << 16 | m[o + 4 * i + 2] << 8 | m[o + 4 * i + 3]) >>> 0;
  for (let i = 16; i < 64; i++) {
    const x = W[i - 15], y = W[i - 2];
    W[i] = (W[i - 16] + ((x >>> 7 | x << 25) ^ (x >>> 18 | x << 14) ^ (x >>> 3)) + W[i - 7] + ((y >>> 17 | y << 15) ^ (y >>> 19 | y << 13) ^ (y >>> 10))) >>> 0;
  }
  let a = h[0], b = h[1], c = h[2], d = h[3], e = h[4], f = h[5], g = h[6], k = h[7];
  for (let i = 0; i < 64; i++) {
    const t1 = (k + ((e >>> 6 | e << 26) ^ (e >>> 11 | e << 21) ^ (e >>> 25 | e << 7)) + ((e & f) ^ (~e & g)) + K256[i] + W[i]) >>> 0;
    const t2 = (((a >>> 2 | a << 30) ^ (a >>> 13 | a << 19) ^ (a >>> 22 | a << 10)) + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
    k = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
  }
  h[0] = (h[0] + a) >>> 0; h[1] = (h[1] + b) >>> 0; h[2] = (h[2] + c) >>> 0; h[3] = (h[3] + d) >>> 0;
  h[4] = (h[4] + e) >>> 0; h[5] = (h[5] + f) >>> 0; h[6] = (h[6] + g) >>> 0; h[7] = (h[7] + k) >>> 0;
}

// El resumen de `m`, siguiendo desde un estado al que ya se le han dado `hechos` bytes (múltiplo de 64)
function resumen(estado, hechos, m) {
  const h = estado.slice();
  let o = 0;
  for (; o + 64 <= m.length; o += 64) comprimir(h, m, o);
  const cola = new Uint8Array(m.length - o < 56 ? 64 : 128), v = new DataView(cola.buffer), bits = (hechos + m.length) * 8;
  cola.set(m.subarray(o));
  cola[m.length - o] = 0x80;
  v.setUint32(cola.length - 8, Math.floor(bits / 4294967296));
  v.setUint32(cola.length - 4, bits >>> 0);
  for (let i = 0; i < cola.length; i += 64) comprimir(h, cola, i);
  const sale = new Uint8Array(32), vs = new DataView(sale.buffer);
  h.forEach((x, i) => vs.setUint32(4 * i, x));
  return sale;
}
const sha256 = m => resumen(H0, 0, m);

// HMAC-SHA256 con una clave de hasta 64 bytes: devuelve la función que sella un mensaje (los dos primeros bloques, ya hechos)
function hmacDe(clave) {
  const dentro = new Uint8Array(64).fill(0x36), fuera = new Uint8Array(64).fill(0x5c), hd = H0.slice(), hf = H0.slice();
  clave.forEach((b, i) => { dentro[i] ^= b; fuera[i] ^= b; });
  comprimir(hd, dentro, 0);
  comprimir(hf, fuera, 0);
  return m => resumen(hf, 64, resumen(hd, 64, m));
}

const AZAR = 16, SELLO = 32;
const junta = (...trozos) => { const s = new Uint8Array(trozos.reduce((n, t) => n + t.length, 0)); let o = 0; for (const t of trozos) { s.set(t, o); o += t.length; } return s; };
const letras = t => new TextEncoder().encode(t);

function deClave(clave) {
  const h = hmacDe(clave);
  return { cifrar: hmacDe(h(letras('cifrar'))), firmar: hmacDe(h(letras('firmar'))) };
}
function mezclar(cifrar, azar, datos) {
  const sale = new Uint8Array(datos.length), bloque = new Uint8Array(AZAR + 4), v = new DataView(bloque.buffer);
  bloque.set(azar);
  for (let i = 0, n = 0; i < datos.length; i += 32, n++) {
    v.setUint32(AZAR, n);
    const chorro = cifrar(bloque), fin = Math.min(32, datos.length - i);
    for (let j = 0; j < fin; j++) sale[i + j] = datos[i + j] ^ chorro[j];
  }
  return sale;
}
function cerrarSobre(clave, contexto, datos) {
  const k = deClave(clave), azar = crypto.getRandomValues(new Uint8Array(AZAR)), cifrado = mezclar(k.cifrar, azar, datos);
  return junta(azar, cifrado, k.firmar(junta(letras(contexto), new Uint8Array(1), azar, cifrado)));
}
function abrirSobre(clave, contexto, sobre) {
  if (sobre.length < AZAR + SELLO) throw new Error('sobre corto');
  const k = deClave(clave), azar = sobre.subarray(0, AZAR), cifrado = sobre.subarray(AZAR, sobre.length - SELLO), sello = sobre.subarray(sobre.length - SELLO);
  const bueno = k.firmar(junta(letras(contexto), new Uint8Array(1), azar, cifrado));
  let distinto = 0;
  for (let i = 0; i < SELLO; i++) distinto |= bueno[i] ^ sello[i];
  if (distinto) throw new Error('sello malo');
  return mezclar(k.cifrar, azar, cifrado);
}
// Por si un navegador calculara distinto: sin esto bien, no se cifra nada
const CIFRADO_BIEN = Array.from(sha256(letras('abc')).subarray(0, 4)).join() === '186,120,22,191';
