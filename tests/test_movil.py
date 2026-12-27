"""Mandar facturas desde el móvil a la carpeta abierta (`movil`): el modo propio del portal, sin despacho."""

import base64
import hashlib
import hmac
import http.client
import json
import secrets
import shutil
import subprocess
from pathlib import Path
from urllib.parse import quote

import pytest

from facturas import movil
from facturas.bandeja import Bandeja
from facturas.ejemplo import crear as ejemplo
from facturas.movil import Movil, Sobre, SobreMalo
from tests.test_pantalla import b, pedir  # noqa: F401

FOTO = b"\xff\xd8\xff\xe0" + b"\0" * 40


@pytest.fixture
def carpeta(tmp_path):
    ejemplo(tmp_path)
    return tmp_path


def _pedir(url):
    host, puerto = url.split("/")[2].split(":")

    def pedir(metodo, ruta, cuerpo=None, **cab):  # noqa: F811
        c = http.client.HTTPConnection(host, int(puerto), timeout=5)
        c.request(metodo, ruta, cuerpo, cab)
        r = c.getresponse()
        crudo = r.read()
        return r.status, (json.loads(crudo) if "json" in r.headers["Content-Type"] else crudo)

    return pedir


def _subida(sobre, nombre, contenido, peticion=None):
    """Lo que manda la página: el fichero con su nombre, en un sobre."""
    datos = json.dumps({"nombre": nombre, "peticion": peticion}).encode()
    return sobre.cerrar("subir", len(datos).to_bytes(2, "big") + datos + contenido)


def test_cerrado_hasta_que_alguien_lo_abre_y_solo_deja_subir(carpeta):
    m = Movil(carpeta, host="127.0.0.1")
    v = m.ver()
    assert v["abierto"] is False and "url" not in v and v["llegadas"] == []
    v = m.abrir()
    try:
        assert v["abierto"] and v["url"].startswith("http://127.0.0.1:") and len(v["qr"]) == len(v["qr"][0]) > 20
        assert m.abrir()["url"] == v["url"]  # abrirlo otra vez no cambia el enlace ni la clave
        direccion, clave = v["url"].split("#k=")  # la clave va detrás de «#»: el navegador no la manda
        sobre = Sobre(base64.urlsafe_b64decode(clave + "="))
        pedir, ruta = _pedir(direccion), "/" + direccion.split("/", 3)[3]  # noqa: F811
        assert pedir("GET", ruta)[0] == 200 and pedir("GET", "/portal.js")[0] == 200 and pedir("GET", "/portal-cifrado.js")[0] == 200
        estado, cifrado = pedir("GET", ruta + "/datos")
        assert estado == 200 and b"Bar de Ejemplo" not in cifrado  # por la red no va nada legible
        datos = json.loads(sobre.abrir("datos", cifrado))
        assert datos == {"propio": True, "negocio": "Bar de Ejemplo", "peticiones": [], "plazos": [], "subidas": []}  # ni peticiones ni importes
        assert pedir("GET", "/p/" + "x" * 43 + "/datos")[0] == 404 and pedir("GET", ruta + "/logo")[0] == 404
        buena = _subida(sobre, "foto 1.jpg", FOTO)
        assert pedir("POST", ruta + "/subir", buena)[0] == 404  # sin la cabecera de la página
        assert pedir("POST", ruta + "/responder", b'{"id": 1, "texto": "hola"}', **{"X-Portal": "1"})[0] == 404  # no hay a quién contestar
        # quien solo ha visto el enlace (sin la clave) no puede mandar nada: ni sin cifrar, ni con otra clave, ni tocando un sobre bueno
        assert pedir("POST", ruta + "/subir", FOTO, **{"X-Portal": "1", "X-Nombre": quote("foto 1.jpg")})[0] == 400
        assert pedir("POST", ruta + "/subir", _subida(Sobre(), "foto 1.jpg", FOTO), **{"X-Portal": "1"})[0] == 400
        assert pedir("POST", ruta + "/subir", buena[:-1] + bytes([buena[-1] ^ 1]), **{"X-Portal": "1"})[0] == 400
        assert not list(carpeta.glob("portal-*"))
        assert pedir("POST", ruta + "/subir", _subida(sobre, "virus.jpg", b"MZ\x90\0"), **{"X-Portal": "1"})[0] == 409
        estado, r = pedir("POST", ruta + "/subir", buena, **{"X-Portal": "1"})
        assert estado == 200 and json.loads(sobre.abrir("datos", r))["subidas"][0]["fichero"].endswith("foto 1.jpg")
        assert pedir("POST", ruta + "/subir", buena, **{"X-Portal": "1"})[0] == 400  # el mismo sobre, copiado de la wifi, no vale dos veces
        llegada = next(carpeta.glob("portal-*foto 1.jpg"))
        assert llegada.read_bytes() == FOTO and llegada.name in [f.name for _, f in Bandeja(carpeta).nuevas()]  # en la carpeta, por leer
        v = m.ver()
        assert v["llegadas"] == [llegada.name] and v["sin_leer"] >= 1
    finally:
        assert m.cerrar()["abierto"] is False
    with pytest.raises(OSError):
        pedir("GET", ruta)  # cerrado: ya no escucha
    otro = m.abrir()
    try:
        assert otro["url"].split("#k=")[0] != direccion and otro["url"].split("#k=")[1] != clave  # cada vez, enlace y clave nuevos
    finally:
        m.cerrar()


def test_se_cierra_solo_si_no_se_usa(carpeta, monkeypatch):
    monkeypatch.setattr(movil, "MINUTOS", 0)
    m = Movil(carpeta, host="127.0.0.1")
    m.abrir()
    m._vigilar(m._servidor)  # lo que hace el hilo que vigila, sin esperar
    assert m.ver()["abierto"] is False


def test_sin_red_lo_dice(carpeta, monkeypatch):
    monkeypatch.setattr(movil, "ip_local", lambda: None)
    with pytest.raises(OSError, match="wifi"):
        Movil(carpeta).abrir()


def test_la_pantalla_lo_abre_y_lo_cierra(b, pedir, monkeypatch):  # noqa: F811
    monkeypatch.setattr(movil, "ip_local", lambda: "127.0.0.1")
    assert pedir("GET", "/api/movil")[1]["abierto"] is False
    v = pedir("POST", "/api/movil", {"abrir": True})[1]
    assert v["abierto"] and "/p/" in v["url"] and pedir("GET", "/api/movil")[1]["url"] == v["url"]
    assert pedir("POST", "/api/movil", {"abrir": False})[1]["abierto"] is False
    monkeypatch.setattr(movil, "ip_local", lambda: None)
    assert pedir("POST", "/api/movil", {"abrir": True})[0] == 409


def test_el_sobre():
    s = Sobre()
    for n in (0, 1, 31, 32, 33, 5000):
        claro = secrets.token_bytes(n)
        cerrado = s.cerrar("subir", claro)
        assert len(cerrado) == n + 48 and (n < 8 or claro not in cerrado)
        with pytest.raises(SobreMalo):
            Sobre(s.clave).abrir("datos", cerrado)  # en otro contexto
        with pytest.raises(SobreMalo):
            Sobre().abrir("subir", cerrado)  # con otra clave
        assert s.abrir("subir", cerrado) == claro
        with pytest.raises(SobreMalo):
            s.abrir("subir", cerrado)  # dos veces
    assert s.cerrar("datos", b"igual") != s.cerrar("datos", b"igual")  # cada sobre, con su azar
    with pytest.raises(SobreMalo):
        s.abrir("subir", b"corto")
    with pytest.raises(SobreMalo):
        s.subida(s.cerrar("subir", b"\0\x05no es"))


CRUCE = """
const fs = require('fs'), crypto = require('crypto').webcrypto;
const f = new Function('crypto', fs.readFileSync(process.argv[2], 'utf8') + '; return { sha256, hmacDe, cerrarSobre, abrirSobre, CIFRADO_BIEN };')(crypto);
const hex = b => Buffer.from(b).toString('hex'), de = h => new Uint8Array(Buffer.from(h, 'hex'));
const [orden, clave, contexto] = process.argv.slice(3), datos = fs.readFileSync(0, 'utf8').trim();
if (orden === 'sha') console.log(hex(f.sha256(de(datos))), f.CIFRADO_BIEN);
else if (orden === 'hmac') console.log(hex(f.hmacDe(de(clave))(de(datos))));
else if (orden === 'cerrar') console.log(hex(f.cerrarSobre(de(clave), contexto, de(datos))));
else { try { console.log(hex(f.abrirSobre(de(clave), contexto, de(datos)))); } catch (e) { console.log('ERROR ' + e.message); } }
"""


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el cifrado de la página")
def test_el_cifrado_de_la_pagina_es_el_del_programa(tmp_path):
    """El SHA-256 y el HMAC escritos en `portal-cifrado.js` dan lo que hashlib, y los sobres se abren en los dos sentidos."""
    guion = tmp_path / "cruce.js"
    guion.write_text(CRUCE)
    pagina = Path(movil.__file__).parent / "web" / "portal-cifrado.js"

    def js(orden, clave, contexto, datos):
        return subprocess.run(["node", str(guion), str(pagina), orden, clave, contexto], input=datos, capture_output=True, text=True, check=True).stdout.strip()

    assert js("sha", "", "", b"abc".hex()) == hashlib.sha256(b"abc").hexdigest() + " true"
    for n in (0, 55, 56, 64, 119, 120, 5000):  # los bordes del relleno
        m, k = secrets.token_bytes(n), secrets.token_bytes(32)
        assert js("sha", "", "", m.hex()).split()[0] == hashlib.sha256(m).hexdigest(), n
        assert js("hmac", k.hex(), "", m.hex()) == hmac.digest(k, m, "sha256").hex(), n
    for n in (0, 31, 32, 33, 40_000):
        s, m = Sobre(), secrets.token_bytes(n)
        assert s.abrir("subir", bytes.fromhex(js("cerrar", s.clave.hex(), "subir", m.hex()))) == m, n  # la página cierra, el programa abre
        cerrado = s.cerrar("datos", m).hex()
        assert js("abrir", s.clave.hex(), "datos", cerrado) == m.hex(), n  # y al revés
        assert js("abrir", s.clave.hex(), "subir", cerrado) == "ERROR sello malo"
        assert js("abrir", secrets.token_bytes(32).hex(), "datos", cerrado) == "ERROR sello malo"


def test_el_extracto_del_movil_se_ofrece_en_el_banco(carpeta):
    """Quien tiene el banco en el móvil manda desde allí el extracto: decía «recibido ✓» y el programa no volvía a nombrarlo."""
    from datetime import date

    from facturas import resumen
    from facturas.banco import Banco
    from facturas.portal import Portal

    m = Movil(carpeta, host="127.0.0.1")
    url = m.abrir()["url"]
    try:
        direccion, clave = url.split("#k=")
        sobre, ruta = Sobre(base64.urlsafe_b64decode(clave + "=")), "/" + direccion.split("/", 3)[3]
        csv = b"Fecha;Concepto;Importe\n11/01/2026;PAGO RARO;-50,00\n"
        assert _pedir(direccion)("POST", ruta + "/subir", _subida(sobre, "movimientos cuenta.csv", csv), **{"X-Portal": "1"})[0] == 200
        assert m.ver()["extractos"] == 1  # en el mismo cuadro, con el enlace a «Banco»
    finally:
        m.cerrar()
    b = Bandeja(carpeta)
    (x,) = Banco(b).ver()["recibidos"]
    assert (x["nombre"], x["movil"]) == ("movimientos cuenta.csv", True)
    assert "1 extracto recibido sin añadir en «Banco»" in [c["dicho"] for c in resumen.ver(b, date(2026, 4, 2))["pendiente"]]
    # si la carpeta es de un cliente del despacho, lo que manda el despacho desde su móvil no sale en el portal como mandado por él
    p = Portal(b)
    p.enlace_nuevo("http://127.0.0.1:8350")
    p.subir("del cliente.pdf", b"%PDF-1.4\n")
    assert [s["nombre"] for s in p.para_el_cliente(date(2026, 4, 2))["subidas"]] == ["del cliente.pdf"] and [s["movil"] for s in p.mandado()] == [False, True]
    # lo que llegó antes de que se apuntara por dónde: sin portal, solo pudo ser así
    d = p.leer()
    b._escribir("portal.json", d | {"enlace": None, "subidas": [{k: v for k, v in s.items() if k not in ("movil", "nombre")} for s in d["subidas"]]})
    assert [(x["nombre"], x["movil"]) for x in Banco(b).ver()["recibidos"]] == [("movimientos cuenta.csv", True)]


HOJAS = r"""
const fs = require('fs'), [cifrado, pagina, clave] = process.argv.slice(2), js = fs.readFileSync(pagina, 'utf8');
const trozo = js.slice(js.indexOf('// Las hojas ya fotografiadas se guardan'), js.indexOf('async function subir(fichero, peticion)'));
const guardado = new Map();  // lo justo de IndexedDB: un almacén con sus claves, y cada cosa que se pide contesta después
const luego = (r, valor) => { r.result = valor; queueMicrotask(() => r.onsuccess && r.onsuccess()); return r; };
const almacen = {
  put: (v, k) => { guardado.set(k, v); return luego({}); }, delete: k => { guardado.delete(k); return luego({}); }, get: k => luego({}, structuredClone(guardado.get(k))),
  openCursor: () => { const ks = [...guardado.keys()], r = {}, va = i => luego(r, i < ks.length ? { value: guardado.get(ks[i]), delete: () => guardado.delete(ks[i]), continue: () => va(i + 1) } : null); return va(0); },
};
const indexedDB = { open: () => luego({ result: null }, { createObjectStore() {}, close() {}, transaction: () => { const t = { objectStore: () => almacen }; setTimeout(() => t.oncomplete(), 5); return t; } }) };
const abrir = (base, CLAVE) => new Function('base', 'CLAVE', 'indexedDB', fs.readFileSync(cifrado, 'utf8') + `
  const CON_CLAVE = Boolean(CLAVE) && CIFRADO_BIEN, hojas = [], verEscaner = () => {}, jpeg = c => c.enJpeg, lienzo = async b => ({ de: await b.text() });
  ${trozo}
  return { hojas, guardarHojas, recuperarHojas };`)(base, CLAVE, indexedDB);
const foto = t => ({ enJpeg: Promise.resolve(new Blob([t])) }), crudo = async b => Buffer.from(b instanceof Blob ? await b.arrayBuffer() : b).toString('latin1');
(async () => {
  const sale = {}, suya = clave ? new Uint8Array(Buffer.from(clave, 'hex')) : null, a = abrir('/p/uno', suya);
  a.hojas.push(foto('FACTURA SECRETA 1'), foto('FACTURA SECRETA 2'));
  await a.guardarHojas();
  sale.en_claro = (await Promise.all(guardado.get('/p/uno').van.map(crudo))).join().includes('SECRETA');
  const otra = abrir('/p/uno', suya);  // la página se ha vuelto a cargar
  await otra.recuperarHojas();
  sale.vuelven = otra.hojas.map(x => x.de);
  if (suya) { const sin = abrir('/p/uno', suya.map(x => x ^ 1)); await sin.recuperarHojas(); sale.con_otra_clave = sin.hojas.length; }
  guardado.set('/p/de antes', { cuando: Date.now() - 2 * 86400000, van: [new Blob(['vieja'])] });
  guardado.set('/p/de hoy', { cuando: Date.now(), van: [new Blob(['x'])] });
  await abrir('/p/dos', suya).recuperarHojas();
  sale.quedan = [...guardado.keys()];
  otra.hojas.length = 0;
  await otra.guardarHojas();
  sale.mandadas = [...guardado.keys()];
  console.log(JSON.stringify(sale));
})();
"""


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
@pytest.mark.parametrize("clave", ["", secrets.token_bytes(32).hex()])
def test_las_hojas_a_medias_no_se_quedan_en_el_movil(tmp_path, clave):
    """Las fotos de una factura a medias se guardan en el navegador del móvil. «Desde el móvil» la dirección es otra cada vez, y nadie las volvía a encontrar para quitarlas: van cifradas
    con la clave del acceso, que se pierde con la pestaña. En el portal, al día siguiente se quitan también las de un enlace de antes."""
    guion = tmp_path / "hojas.js"
    guion.write_text(HOJAS)
    web = Path(movil.__file__).parent / "web"
    r = json.loads(subprocess.run(["node", str(guion), str(web / "portal-cifrado.js"), str(web / "portal-cliente.js"), clave], capture_output=True, text=True, check=True).stdout)
    assert r["en_claro"] == (not clave) and r["vuelven"] == ["FACTURA SECRETA 1", "FACTURA SECRETA 2"] and not r.get("con_otra_clave")
    assert r["quedan"] == ["/p/uno", "/p/de hoy"] and r["mandadas"] == ["/p/de hoy"]
