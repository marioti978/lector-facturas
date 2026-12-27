"""Lo que salió en el repaso de las pantallas del 22-dic-2026 (niveles y guía, móvil y portal, leer desde la pantalla, la puerta),
para que no vuelva. Cada prueba dice qué pasaba."""
import json
from datetime import date
from pathlib import Path

import pytest

from facturas import mensuales, recuperar
from facturas.apuntes import de_facturas
from facturas.bandeja import corregir
from facturas.leer import normalizar
from tests.test_pantalla import BUENA, b, estado, meter, pedir  # noqa: F401 (moldes)
from tests.test_pantalla import TEXTO as TEXTO_A

# --- La fecha que escribe el modelo: «05/11/2026» se guardaba tal cual, la factura pasaba sola y las pantallas dejaban de abrir ---

def test_la_fecha_es_una_fecha_o_no_es_nada():
    from facturas.comprobar import fecha_iso

    for escrita, buena in (("2026-11-05", "2026-11-05"), ("05/11/2026", "2026-11-05"), ("5-11-2026", "2026-11-05"), ("05.11.2026", "2026-11-05"),
                           ("2026-1-5", "2026-01-05"), ("2026/11/05", "2026-11-05"), ("2026-11-05T00:00:00", "2026-11-05"), (" 2026-11-05 ", "2026-11-05")):
        assert fecha_iso(escrita) == buena, escrita
    for mala in ("2026", "2026-13-45", "2026-02-30", "31/02/2026", "5 de noviembre de 2026", "05/11/26", "20261105", "", None, 7, "0026-11-05", "31/12/9999"):
        assert fecha_iso(mala) == "", mala


def test_las_ordenes_de_terminal_entienden_las_fechas_como_las_pantallas(monkeypatch, capsys):
    import pytest

    from facturas.__main__ import _dia, main

    assert _dia("10/05/2026") == _dia("2026-05-10") == "2026-05-10" and _dia("") == ""
    monkeypatch.setattr("sys.argv", ["facturas", "recibidas", "no-existe", "pagada", "F1", "--vencimiento", "30/02/2026"])
    with pytest.raises(SystemExit):
        main()
    assert "no es una fecha: escríbela como 10/05/2026" in capsys.readouterr().err
    cruda = {**BUENA, "iva": [{"tipo": 10, "base": "1.000,00", "cuota": "100,00"}], "total": "1.100,00", "recargo": "", "retencion": ""}
    assert normalizar({**cruda, "fecha": "03/02/2026"})["fecha"] == "2026-02-03"  # lo que devuelve Ollama o la API
    assert normalizar({**cruda, "fecha": "3 de febrero de 2026"})["fecha"] == ""


def test_una_fecha_que_no_se_entiende_no_pasa_sola(b):  # noqa: F811
    uno = meter(b, "uno", {**BUENA, "fecha": "03/02/2026"})  # como viene impresa: se entiende
    dos = meter(b, "dos", {**BUENA, "numero_factura": "F-0013", "fecha": "3 de febrero de 2026"})
    tres = meter(b, "tres", {**BUENA, "numero_factura": "F-0014", "fecha": "2026-13-45"})
    f = {x["id"]: x for x in b.todas()}
    assert (f[uno]["estado"], f[uno]["datos"]["fecha"]) == ("sola", "2026-02-03")
    for i in (dos, tres):
        assert (f[i]["estado"], f[i]["datos"]["fecha"]) == ("revisar", "") and "sin fecha" in [m["texto"] for m in f[i]["motivos"]]


def _como_antes(b, i, fecha):  # noqa: F811
    """Deja la factura como la guardaba el programa antes de comprobar la fecha: tal cual la escribió el modelo, y pasando sola."""
    with b._db() as db:
        r = db.execute("SELECT lectura, datos FROM facturas WHERE id = ?", (i,)).fetchone()
        l, d = json.loads(r["lectura"]), json.loads(r["datos"])
        l["leido"]["fecha"] = d["fecha"] = fecha
        db.execute("UPDATE facturas SET lectura = ?, datos = ?, motivos = '[]', estado = 'sola' WHERE id = ?", (json.dumps(l), json.dumps(d), i))


def test_una_carpeta_leida_antes_con_fechas_raras_se_abre(b, pedir):  # noqa: F811
    """Daban 500 «Inicio», «Para decidir» y «paso a paso», y 404 el trimestre y el año, hasta dar con la factura (que pasaba sola)."""
    uno, dos = meter(b, "uno"), meter(b, "dos", {**BUENA, "numero_factura": "F-0013"})
    _como_antes(b, uno, "03/02/2026")
    _como_antes(b, dos, "3 de febrero de 2026")
    for ruta in ("resumen", "pasos", "decidir", "trimestre/2026/1", "anual/2026", "tesoreria", "banco", "contabilidad/2026", "perfil", "facturas"):
        assert pedir("GET", "/api/" + ruta)[0] == 200, ruta
    f = {x["id"]: x for x in b.todas()}
    assert (f[uno]["estado"], f[uno]["datos"]["fecha"]) == ("sola", "2026-02-03")
    assert (f[dos]["estado"], f[dos]["datos"]["fecha"]) == ("revisar", "") and [m["texto"] for m in f[dos]["motivos"]] == ["sin fecha"]
    with b._db() as db:  # y queda escrito: no se repasa cada vez
        assert json.loads(db.execute("SELECT datos FROM facturas WHERE id = ?", (uno,)).fetchone()["datos"])["fecha"] == "2026-02-03"
    avisos = [a["texto"] for a in pedir("GET", "/api/trimestre/2026/1")[1]["avisos"]]
    assert any(t.startswith("Facturas sin revisar") and "dos.pdf" in t for t in avisos)  # la que se queda sin fecha se dice


def test_quien_recibe_una_fecha_rara_no_revienta():
    """Cinturón: aunque a `apuntes` o a `mensuales` les llegue una fecha que no lo es, la saltan."""
    rara = [{"id": "x", "fichero": "x.pdf", "estado": "sola", "datos": {**BUENA, "fecha": f}} for f in ("03/02/2026", "2026", "2026-13-45")]
    assert de_facturas(rara, {}, 2026, {}) == []
    assert mensuales.huecos([("03/02/2026", 10), ("2026", 10), ("2026-01-05", 10), ("2026-02-05", 10), ("2026-03-05", 10), ("2026-05-05", 10)],
                            date(2026, 6, 1)) == [(2026, 4)]


def test_lo_que_escribe_una_persona_tambien():
    escrita, avisos, _ = corregir({**BUENA, "fecha": "03/02/2026"})  # un navegador sin casilla de fecha
    assert escrita["fecha"] == "2026-02-03" and "falta la fecha" not in [a["texto"] for a in avisos]
    escrita, avisos, _ = corregir({**BUENA, "fecha": "ayer"})
    assert escrita["fecha"] == "" and "falta la fecha" in [a["texto"] for a in avisos]
    assert "la fecha es futura" in [a["texto"] for a in corregir({**BUENA, "fecha": "2099-01-01"})[1]]


# --- Los guiones de las páginas, con node y una página de mentira: lo justo para cargarlos y pulsar teclas ---

PAGINA = r"""
const fs = require('fs'), vm = require('vm');
const dichos = [], oyentes = {}, ids = {};
const apunta = a => { for (const x of a) if (typeof x === 'string') dichos.push(x); };
// «Lo que sea»: cualquier cosa que se le pida o se le llame da otro igual; lo que se le pone, lo guarda
function cosa(suyo = {}) {
  return new Proxy(function () {}, {
    get: (_, k) => k in suyo ? suyo[k] : k === Symbol.toPrimitive ? () => '' : k === Symbol.iterator ? function* () {} : k === 'then' ? undefined : (suyo[k] = cosa()),
    set: (_, k, v) => { if (k === 'textContent') apunta([v]); suyo[k] = v; return true; },
    apply: (_, __, a) => { apunta(a); return cosa(); },
  });
}
const espera = ms => new Promise(r => setTimeout(r, ms));
// Carga uno o varios guiones en una página nueva. `mas`: lo que esa página tiene de más o de otra manera; con `suelta`, sin lo de comun.js
function pagina(guiones, mas, suelta = false) {
  const $ = id => ids[id] || (ids[id] = cosa({ disabled: false, hidden: false, dataset: {},
    addEventListener: (que, f) => { oyentes[id + ':' + que] = f; }, requestSubmit: () => oyentes[id + ':submit']({ preventDefault() {} }) }));
  const comun = { $, nodo: (...a) => { apunta(a.slice(1, 2)); return cosa({ hidden: false }); }, euros: String, fecha: String, minuscula: String, avisoLi: (...a) => { apunta(a); return cosa(); },
    avisar: t => dichos.push(t), avisarDecidido: t => dichos.push(t), sinPrisa() {}, LLANOS: ['paso', 'sencillo'], perfil: async () => ({ nivel: 'profesional' }), glosar: x => x, irACasilla() {}, alSoltar() {} };
  const deTamano = { recordado: () => '', recordar() {}, TEMAS: {}, TAMANOS: {}, hayTamano: false, guardarTema() {}, guardarTamano() {}, selectorTema: () => cosa(), selectorTamano: () => cosa() };
  const ctx = { ...deTamano, ...(suelta ? {} : comun),
    document: { addEventListener: (que, f) => { oyentes[que] = f; }, querySelector: q => q === 'dialog[open]' ? null : cosa(), querySelectorAll: () => [], activeElement: cosa(), title: '' },
    window: cosa(), innerWidth: 1366, tamano: 1, location: { hash: '', pathname: '/' }, history: cosa(), matchMedia: () => ({ matches: false }), fetch: async () => ({ ok: true, json: async () => ({}) }),
    setTimeout, clearTimeout, console, Option: function () {}, ...mas };
  vm.createContext(ctx);
  for (const g of [].concat(guiones)) vm.runInContext(fs.readFileSync(g, 'utf8'), ctx, { filename: g });
  return ctx;
}
const tecla = (key, mas = {}) => oyentes.keydown({ key, repeat: false, ctrlKey: false, altKey: false, metaKey: false, target: { closest: q => q.startsWith('#') ? cosa() : null }, preventDefault() {}, ...mas });
"""


def _node(tmp_path, guion, caso, **entorno):
    """Ejecuta `caso` (JavaScript) con la página de mentira y devuelve lo que escribe (JSON). `guion`: nombre en facturas/web."""
    import os
    import shutil
    import subprocess
    from pathlib import Path

    import facturas

    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar el guion de las páginas")
    f = tmp_path / "caso.js"
    f.write_text(PAGINA + "\nconst GUION = process.argv[2];\n(async () => {\n" + caso + "\n})().catch(e => { console.error(e); process.exit(1); });\n")
    r = subprocess.run(["node", str(f), str(Path(facturas.__file__).parent / "web" / guion)], capture_output=True, text=True, timeout=60,
                       env={**os.environ, **entorno}, check=False)
    assert r.returncode == 0, r.stderr[-2000:]
    return json.loads(r.stdout)


def test_una_tecla_mantenida_decide_una_sola_cosa(tmp_path):
    """En «Para decidir», «a» o «x» un segundo de más aprobaba o apartaba también las siguientes de la cola, sin haberlas visto."""
    caso = r"""
    let cosas = ['a', 'b', 'c', 'd'].map(id => ({ id, tipo: 'factura', gravedad: 'revisa', titulo: id, importe: 1, motivos: [], objetivo: id, enlace: '/', enlace_texto: 'Ver',
      acciones: [{ texto: 'Aprobar', accion: 'aprobar', datos: {} }, { texto: 'Apartar', accion: 'apartar' }] }));
    const mandado = [], cola = () => ({ ok: true, negocio: 'Bar', tipos: { factura: 'Facturas' }, cuenta: { factura: cosas.length }, cosas });
    pagina(GUION, { fetch: async () => ({ ok: true, status: 200, json: async () => cola() }), pedir: async (ruta, cuerpo) => {
      if (!cuerpo) return cola();
      mandado.push(ruta + ' ' + cuerpo.id);
      await espera(15);
      cosas = cosas.filter(c => c.id !== cuerpo.id);
      return { ok: true };
    } });
    await espera(20);
    tecla('x');
    for (let i = 0; i < 40; i++) { await espera(3); tecla('x', { repeat: true }); }  // la tecla sigue puesta: el teclado la repite
    await espera(60);
    const mantenida = mandado.splice(0);
    tecla('a'); tecla('a');  // dos pulsaciones seguidas, sin esperar a que acabe la primera
    await espera(80);
    console.log(JSON.stringify({ mantenida, doble: mandado, quedan: cosas.length }));
    """
    assert _node(tmp_path, "decidir.js", caso) == {"mantenida": ["apartar a"], "doble": ["aprobar b"], "quedan": 2}
    # con el foco en otro sitio, quien escribe «panaderia» (parece que hay un buscador) no está decidiendo nada; ni con un cuadro delante
    fuera = caso.replace("tecla('a'); tecla('a');", "for (const x of 'panaderia') tecla(x, { target: { closest: () => null } });")
    assert fuera != caso and _node(tmp_path, "decidir.js", fuera) == {"mantenida": ["apartar a"], "doble": [], "quedan": 3}


def test_ctrl_intro_mantenido_aprueba_una_sola_factura(tmp_path):
    """En «Facturas», Ctrl + Intro mantenido aprobaba la abierta y las que iban saliendo detrás, con sus avisos sin leer."""
    caso = r"""
    const facturas = ['a', 'b', 'c'].map(id => ({ id, fichero: id + '.pdf', estado: 'revisar', motivos: [], otra_lectura: {},
      datos: { emisor: id, nif_emisor: '', numero_factura: id, fecha: '2026-02-03', recargo: 0, retencion: 0, total: 1, iva: [] } }));
    const mandado = [];
    pagina(GUION, { pedir: async (ruta, cuerpo) => {
      if (ruta === 'facturas') return { ok: true, negocio: 'Bar', facturas: facturas.map(x => ({ ...x })) };
      if (ruta === 'leer') return { ok: true, sin_leer: 0, leyendo: false, dicho: '', error: '' };
      if (ruta.startsWith('paginas/')) return { ok: true, paginas: 0, esta: true };
      await espera(ruta === 'comprobar' ? 4 : 12);
      if (ruta === 'comprobar') return { ok: true, avisos: [], datos: { total: 1, iva: [] }, suma: 1 };
      mandado.push(ruta + ' ' + cuerpo.id);
      facturas.find(x => x.id === cuerpo.id).estado = 'aprobada';
      return { ok: true, pasan: [] };
    } });
    await espera(40);
    tecla('Enter', { ctrlKey: true });
    for (let i = 0; i < 40; i++) { await espera(3); tecla('Enter', { ctrlKey: true, repeat: true }); }
    await espera(80);
    const mantenida = mandado.splice(0);
    tecla('Enter', { ctrlKey: true }); tecla('Enter', { ctrlKey: true });  // dos veces seguidas
    await espera(120);
    console.log(JSON.stringify({ mantenida, doble: mandado }));
    """
    assert _node(tmp_path, "pantalla.js", caso) == {"mantenida": ["aprobar a"], "doble": ["aprobar b"]}


def test_para_decidir_dice_por_que_no_se_abre(tmp_path):
    """Si el servidor no da la cola, la página se quedaba en blanco y sin decir nada."""
    caso = r"""
    pagina(GUION, { fetch: async () => ({ ok: false, status: 500, json: async () => ({ error: 'x' }) }), pedir: async () => { throw new Error('No se ha podido abrir.'); } });
    await espera(30);
    console.log(JSON.stringify(dichos.filter(t => t.includes('No se ha podido'))));
    """
    assert _node(tmp_path, "decidir.js", caso) == ["No se ha podido abrir."]


def test_para_decidir_dice_lo_que_queda_y_cuanto_sale(tmp_path):
    """El día del plazo ponía «Para saber»; el 390, como si se pagara; y en los niveles llanos, «303: 210,00 €» en lugar de qué es."""
    caso = r"""
    const plazo = { id: 'p', tipo: 'plazo', gravedad: 'antes', rotulo: 'Vence hoy', titulo: '303, 130, 390 del 4T', llano: 'IVA del trimestre…', importe: null, motivos: [], objetivo: '/x', enlace: '/x', enlace_texto: 'Ver',
      importes: [['303', 210], ['130', -75], ['390', 838], ['100', -40]], acciones: [] };
    const sale = {};
    for (const [nivel, modelos_llanos] of [['profesional', {}], ['sencillo', { 303: 'IVA del trimestre' }]]) {
      pagina(GUION, { perfil: async () => ({ nivel, modelos_llanos }), pedir: async () => ({ ok: true, negocio: 'Bar', tipos: { plazo: 'Plazo' }, cuenta: { plazo: 1 }, cosas: [plazo] }) });
      await espera(30);
      const desde = dichos.lastIndexOf('Vence hoy');
      sale[nivel] = dichos.slice(desde).filter(t => /303|130|390|100|Vence|Para saber/.test(t));
    }
    console.log(JSON.stringify(sale));
    """
    r = _node(tmp_path, "decidir.js", caso)
    assert r["profesional"][-4:] == ["303: 210 € a pagar", "130: nada que pagar", "390: informativo, no se paga nada", "100: 40 € a devolver"] and r["profesional"][0] == "Vence hoy"
    assert r["sencillo"][-4] == "IVA del trimestre (303): 210 € a pagar" and "Para saber" not in r["sencillo"]


# --- Leer desde la pantalla ---

@pytest.fixture
def ollama(monkeypatch):
    """Un Ollama de mentira en 127.0.0.1: `falla(cuerpo)` dice a qué peticiones de lectura contesta con un error 500."""
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from facturas import lectora, leer

    estado = {"falla": lambda cuerpo: False, "pedido": []}
    buena = {**BUENA, "iva": [{"tipo": 10, "base": "1.000,00", "cuota": "100,00"}], "total": "1.100,00", "recargo": "", "retencion": ""}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            estado["pedido"].append(cuerpo["messages"][0]["content"] if self.path == "/api/chat" else self.path)
            if self.path == "/api/chat" and estado["falla"](cuerpo):
                return self.send_error(500)
            r = json.dumps({"capabilities": ["completion"]} if self.path == "/api/show" else {"message": {"content": json.dumps(buena)}}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(r)))
            self.end_headers()
            self.wfile.write(r)

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(leer, "URL", f"http://127.0.0.1:{s.server_address[1]}/api")
    monkeypatch.setattr(lectora, "URL", leer.URL)
    yield estado
    s.shutdown()
    s.server_close()


def _facturas(b, *nombres):  # noqa: F811
    from facturas.ejemplo import pdf

    for n in nombres:  # con texto de sobra, para que no pase por el OCR
        (b.carpeta / f"{n}.pdf").write_bytes(pdf([(50, 700 - 20 * i, 12, f"Factura {n} de Ejemplo SL, NIF B12345674, total 1100,00") for i in range(3)]))


def test_si_ollama_falla_con_todas_se_para_sin_guardarlas(b, ollama):  # noqa: F811
    """Con Ollama dando error a todo (no le cabe el modelo), las doce facturas quedaban guardadas como «no se pudo leer» y la
    pantalla decía «No hay nada sin leer»: había que escribirlas a mano."""
    from facturas.lectora import Parada, local, tanda

    _facturas(b, "a", "b", "c")
    ollama["falla"] = lambda cuerpo: True
    with pytest.raises(Parada, match="Ollama da error"):
        list(tanda(b, list(b.nuevas()), *local("m", "Bar", "00000001R")[:3]))
    assert not b.todas() and len(list(b.nuevas())) == 3  # ninguna guardada: siguen sin leer
    ollama["falla"] = lambda cuerpo: "Factura b" in cuerpo["messages"][0]["content"]  # solo se le atraganta una: esa es la que no se deja
    hechas = [(f.name, fallo) for f, _, fallo in tanda(b, list(b.nuevas()), *local("m", "Bar", "00000001R")[:3])]
    assert hechas == [("a.pdf", None), ("b.pdf", "HTTPError"), ("c.pdf", None)]
    assert {x["fichero"]: [m["texto"] for m in x["motivos"]] == ["no se pudo leer"] for x in b.todas()} == {"a.pdf": False, "b.pdf": True, "c.pdf": False}


def test_volver_a_leer_las_que_no_se_pudieron_leer(b, pedir):  # noqa: F811
    from facturas.lectora import SIN_LEER

    _facturas(b, "a", "b", "c", "d")
    for (clave, f), lectura in zip(list(b.nuevas()), ({"leido": BUENA, "contraste": None, "visto": False, "coste": 0}, SIN_LEER, SIN_LEER, SIN_LEER)):
        b.guardar(clave, f, TEXTO_A if f.name == "a.pdf" else "", {**lectura, "escaneo": False})
    ids = {x["fichero"]: x["id"] for x in b.todas()}
    b.decidir(ids["c.pdf"], "apartada")  # no era una factura
    b.decidir(ids["d.pdf"], "aprobada", {**BUENA, "numero_factura": "F-0099"})  # escrita a mano
    assert pedir("POST", "/api/leer", {"releer": True})[1]["sin_leer"] == 1
    assert [f.name for _, f in b.nuevas()] == ["b.pdf"]  # solo la que nadie había decidido
    assert {x["fichero"]: x["estado"] for x in b.todas()} == {"a.pdf": "sola", "c.pdf": "apartada", "d.pdf": "aprobada"}
    assert b.releer() == 0


# --- Desde el móvil y el portal ---

from tests.test_portal import PDF, d, molde  # noqa: E402, F401 (moldes)

MOVIL = r"""
const path = require('path');
const CLAVE = 'A'.repeat(43), ENLACE = '/p/' + 'e'.repeat(43);
const pdf = nombre => new File(['hola'], nombre, { type: 'application/pdf' });
// La página del portal en un móvil: si el programa la da como cifrada, lo que trae la dirección detrás de «#» y si el navegador deja guardar
function movil({ cifrado, hash, almacen, tarda = 0 }) {
  const m = { mandado: [], controles: [{ disabled: false }, { disabled: false }], direccion: [], guardado: {}, papel: [], aLaVez: 0, maximo: 0 }, cosas = {};
  const papel = { set fillStyle(v) { m.papel.push('fondo ' + v); }, fillRect() { m.papel.push('relleno'); }, drawImage() { m.papel.push('foto'); } };
  const sinAlmacen = () => { throw new Error('este navegador no deja guardar'); };
  m.ctx = pagina([path.join(path.dirname(GUION), 'portal-cifrado.js'), GUION], {
    document: { documentElement: { dataset: cifrado ? { cifrado: '' } : {}, style: cosa() }, title: '', querySelectorAll: () => m.controles,
      getElementById: id => cosas[id] || (cosas[id] = cosa({ hidden: false, files: [] })),
      createElement: t => t === 'canvas' ? { getContext: () => papel, toBlob: f => f(new Blob(['JPEG'])) } : cosa() },
    location: { pathname: ENLACE, hash },
    sessionStorage: almacen ? { setItem: (k, v) => { m.guardado[k] = v; }, getItem: k => m.guardado[k] ?? null } : { setItem: sinAlmacen, getItem: sinAlmacen },
    history: { replaceState: (...a) => m.direccion.push(a[2]) },
    createImageBitmap: async () => ({ width: 100, height: 50, close() {} }),
    fetch: async (url, o = {}) => {
      m.maximo = Math.max(m.maximo, ++m.aLaVez);
      m.mandado.push({ ruta: url.split('/').pop(), nombre: (o.headers || {})['X-Nombre'] || null,
        cuerpo: !o.body ? null : o.body instanceof File ? 'en claro' : Buffer.from(o.body).toString('base64') });
      await espera(tarda);
      m.aLaVez--;
      return { ok: true, headers: { get: () => 'application/json' }, json: async () => ({ propio: true, negocio: 'Bar', subidas: [], peticiones: [], plazos: [] }) };
    },
    crypto, TextEncoder, TextDecoder, File, Blob, atob }, true);
  m.lema = () => String(cosas.lema && cosas.lema.textContent || '');
  return m;
}
"""


def test_el_movil_sin_la_clave_no_manda_nada_y_con_ella_siempre_cifrado(tmp_path):
    """Con la dirección sin lo de detrás de «#», o en un navegador que no deja guardar (hay lectores de QR así), la página avisaba
    y aun así mandaba la factura en claro por la wifi (y el programa la rechazaba). Ahora, sin clave no sale nada del móvil."""
    import base64

    from facturas.movil import Sobre

    caso = MOVIL + r"""
    const sale = {};
    // 1. Un navegador que no deja guardar nada: la clave de la dirección vale mientras la página siga abierta, y se queda en la dirección
    let m = movil({ cifrado: true, hash: '#k=' + CLAVE, almacen: false });
    await m.ctx.subirFoto(pdf('a.pdf'));
    sale.sinAlmacen = { mandado: m.mandado, direccion: m.direccion };
    // 2. La dirección llega sin la clave (copiada a mano, o reenviada): no se pide ni se manda nada, y se dice arriba
    m = movil({ cifrado: true, hash: '', almacen: true });
    await m.ctx.subirFoto(pdf('a.pdf'));
    await m.ctx.subir(pdf('b.pdf'));
    sale.sinClave = { mandado: m.mandado, apagados: m.controles.map(c => c.disabled), lema: m.lema() };
    // 3. Lo corriente: se guarda para la pestaña y se quita de la dirección
    m = movil({ cifrado: true, hash: '#k=' + CLAVE, almacen: true });
    await m.ctx.subirFoto(pdf('a.pdf'));
    sale.corriente = { rutas: m.mandado.map(x => x.ruta + (x.cuerpo === 'en claro' || x.nombre ? ' en claro' : '')), direccion: m.direccion, guardado: Object.values(m.guardado), apagados: m.controles.map(c => c.disabled) };
    // 4. El portal de un despacho (HTTPS, sin clave): como siempre
    m = movil({ cifrado: false, hash: '', almacen: true });
    await m.ctx.subirFoto(pdf('a.pdf'));
    sale.despacho = { mandado: m.mandado, apagados: m.controles.map(c => c.disabled) };
    console.log(JSON.stringify(sale));
    """
    r = _node(tmp_path, "portal-cliente.js", caso)
    datos, subida = r["sinAlmacen"]["mandado"]
    assert (datos["ruta"], subida["ruta"], subida["nombre"]) == ("datos", "subir", None) and r["sinAlmacen"]["direccion"] == []
    assert Sobre(bytes(32)).subida(base64.b64decode(subida["cuerpo"])) == ("a.pdf", b"hola", None)  # lo abre el programa con la clave del QR
    assert r["sinClave"] == {"mandado": [], "apagados": [True, True], "lema": r["sinClave"]["lema"]} and "falta su clave" in r["sinClave"]["lema"]
    assert r["corriente"] == {"rutas": ["datos", "subir"], "direccion": ["/p/" + "e" * 43], "guardado": ["A" * 43], "apagados": [False, False]}
    assert r["despacho"] == {"mandado": [{"ruta": "datos", "nombre": None, "cuerpo": None}, {"ruta": "subir", "nombre": "a.pdf", "cuerpo": "en claro"}],
                             "apagados": [False, False]}


def test_las_fotos_del_movil_van_sobre_blanco_con_su_nombre_y_de_una_en_una(tmp_path):
    """Un PNG con el fondo transparente llegaba como un JPEG negro; todas las fotos, como «foto.jpg»; y varias elegidas, todas a la vez."""
    caso = MOVIL + r"""
    const m = movil({ cifrado: false, hash: '', almacen: true, tarda: 8 });
    await m.ctx.subirFoto(new File(['x'], 'luz de enero.png', { type: 'image/png' }));
    const una = { nombre: m.mandado.at(-1).nombre, papel: m.papel.splice(0) };
    m.maximo = 0;
    m.ctx.mandar([pdf('a.pdf'), pdf('b.pdf'), pdf('c.pdf')]);
    await espera(120);
    const varias = m.mandado.splice(0).slice(-3).map(x => x.nombre);
    m.ctx.mandar([pdf('d.pdf'), { name: 'rota', get type() { throw new Error('no se deja'); } }, pdf('e.pdf')]);  // una que falla no para las demás
    await espera(120);
    console.log(JSON.stringify({ una, varias, aLaVez: m.maximo, conUnaRota: m.mandado.map(x => x.nombre) }));
    """
    assert _node(tmp_path, "portal-cliente.js", caso) == {"una": {"nombre": "luz%20de%20enero.jpg", "papel": ["fondo #fff", "relleno", "foto"]},
                                                         "varias": ["a.pdf", "b.pdf", "c.pdf"], "aLaVez": 1, "conUnaRota": ["d.pdf", "e.pdf"]}


def test_lo_mandado_se_ensena_con_el_nombre_que_le_dio_el_cliente(b, tmp_path):  # noqa: F811
    """Al enseñar lo mandado, a «2024-factura.pdf» se le quitaba el principio: se tomaba por el número que distingue dos ficheros que
    llegan con el mismo nombre en el mismo segundo."""
    from facturas import portal as del_portal

    p = del_portal.Portal(b)
    guardados = [p.subir("2024-factura.pdf", PDF), p.subir("2024-factura.pdf", PDF)]
    assert len(set(guardados)) == 2 and [s["nombre"] for s in p.para_el_cliente()["subidas"]] == ["2024-factura.pdf"] * 2
    with p._cambiar() as d:  # noqa: F811 (lo subido antes de que se guardara el nombre)
        del d["subidas"][0]["nombre"]
    assert [s["nombre"] for s in p.para_el_cliente()["subidas"]] == ["2024-factura.pdf", ""]
    caso = MOVIL + r"""
    const m = movil({ cifrado: false, hash: '', almacen: true });
    await espera(20);
    dichos.length = 0;
    m.ctx.pintar({ propio: true, negocio: 'Bar', peticiones: [], plazos: [], subidas: [
      { cuando: '2026-12-22T10:00:00+00:00', fichero: 'portal-20261222-100000-2-2024-factura.pdf', nombre: '2024-factura.pdf' },
      { cuando: '2026-12-21T10:00:00+00:00', fichero: 'portal-20261221-100000-luz.pdf', nombre: '' }] });
    console.log(JSON.stringify(dichos.filter(t => /pdf/.test(t)).map(t => t.split(': ')[1])));
    """
    assert _node(tmp_path, "portal-cliente.js", caso) == ["2024-factura.pdf", "luz.pdf"]


def _a(servidor):
    import http.client

    def pedir(metodo, ruta, cuerpo=None, **cab):  # noqa: F811
        c = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=10)
        c.request(metodo, ruta, cuerpo, cab)
        r = c.getresponse()
        crudo = r.read()
        return r.status, (json.loads(crudo) if "json" in r.headers["Content-Type"] else crudo)

    return pedir


@pytest.fixture
def portal(d):  # noqa: F811
    """El portal de un despacho abierto en 127.0.0.1: (servidor, pedir, enlace del cliente «bar-uno», su Portal)."""
    import threading

    from facturas.portal import Portal
    from facturas.portal_servidor import servidor

    uno = Portal(d.bandeja("bar-uno"))
    enlace = uno.enlace_nuevo("http://127.0.0.1:8350").rsplit("/", 1)[1]
    s = servidor(d, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield s, _a(s), f"/p/{enlace}", uno
    s.shutdown()
    s.server_close()


def _a_medias(servidor, ruta, largo, cuerpo):
    """Empieza a mandar un fichero de `largo` bytes y solo llega `cuerpo`. Devuelve la conexión, sin cerrar."""
    import socket

    c = socket.create_connection(("127.0.0.1", servidor.server_port), timeout=10)
    c.sendall(f"POST {ruta}/subir HTTP/1.1\r\nHost: x\r\nX-Portal: 1\r\nX-Nombre: a.pdf\r\nContent-Length: {largo}\r\n\r\n".encode() + cuerpo)
    return c


def test_el_portal_no_guarda_un_fichero_que_llega_a_medias(portal):
    """Si la conexión se cortaba a mitad de envío, el trozo que había llegado se guardaba como si fuera la factura."""
    import socket

    s, pedir, ruta, uno = portal  # noqa: F811
    c = _a_medias(s, ruta, 300_000, PDF + b"0" * 1000)
    c.shutdown(socket.SHUT_WR)  # el móvil pierde la cobertura
    assert c.makefile("rb").readline().split()[1] == b"400"
    c.close()
    assert not list(uno.b.carpeta.glob("portal-*")) and not uno.leer()["subidas"]
    assert pedir("POST", ruta + "/subir", PDF, **{"X-Portal": "1", "X-Nombre": "a.pdf"})[0] == 200  # entero, sí


def test_el_portal_no_espera_para_siempre_a_un_envio_que_no_acaba(portal, monkeypatch):
    """Un envío que mandaba un byte de vez en cuando no se cortaba nunca (el límite era solo para la conexión parada) y se quedaba con
    uno de los turnos. Ahora tiene un plazo para llegar entero."""
    import time

    from facturas import portal_servidor

    s, pedir, ruta, uno = portal  # noqa: F811
    monkeypatch.setattr(portal_servidor, "PLAZO", 0.4)
    c = _a_medias(s, ruta, 300_000, PDF)
    empieza = time.monotonic()
    for _ in range(40):  # sigue goteando: nunca está parada 30 s
        try:
            c.sendall(b"0")
        except OSError:  # el servidor ya ha cortado
            break
        time.sleep(0.05)
    assert c.makefile("rb").readline().split()[1] == b"400" and time.monotonic() - empieza < 10
    c.close()
    assert not list(uno.b.carpeta.glob("portal-*")) and not uno.leer()["subidas"]
    assert s.turno.acquire(blocking=False)  # el turno ha quedado libre
    s.turno.release()
    monkeypatch.setattr(portal_servidor, "PLAZO", 600)
    assert pedir("POST", ruta + "/subir", PDF, **{"X-Portal": "1", "X-Nombre": "a.pdf"})[0] == 200


def test_el_portal_contesta_a_lo_que_no_es_una_respuesta(portal):
    """{"id": Infinity} dejaba la petición sin contestar (un error sin recoger en el servidor)."""
    _, pedir, ruta, uno = portal  # noqa: F811
    i = uno.pedir("El extracto de marzo", "persona")
    for raro in ('{"id": Infinity, "texto": "x"}', '{"id": 1e999}', '{"id": NaN}', "null", '"hola"', "[1]", "{}", "no es json"):
        assert pedir("POST", ruta + "/responder", raro, **{"X-Portal": "1"})[0] == 400, raro
    assert pedir("POST", ruta + "/responder", json.dumps({"id": i, "texto": "Mandado"}), **{"X-Portal": "1"})[0] == 200


def test_el_portal_atiende_pocos_envios_a_la_vez(d, monkeypatch):  # noqa: F811
    """Dieciséis envíos de 20 MB a la vez llevaban el programa de 38 a 538 MB. Ahora esperan su turno, y si no llega, se les dice."""
    import threading

    from facturas import portal_servidor
    from facturas.portal import Portal

    monkeypatch.setattr(portal_servidor, "A_LA_VEZ", 1)
    monkeypatch.setattr(portal_servidor, "ESPERA", 0.3)
    ruta = "/p/" + Portal(d.bandeja("bar-uno")).enlace_nuevo("http://127.0.0.1:8350").rsplit("/", 1)[1]
    s = portal_servidor.servidor(d, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _a(s)
        lento = _a_medias(s, ruta, len(PDF), PDF[:5])  # uno que va llegando despacio tiene el turno
        for _ in range(500):  # hasta que el servidor lo ha atendido
            if not s.turno.acquire(blocking=False):
                break
            s.turno.release()
            __import__("time").sleep(0.01)
        estado, r = pedir("POST", ruta + "/subir", PDF, **{"X-Portal": "1", "X-Nombre": "b.pdf"})
        assert estado == 503 and "a la vez" in r["error"]
        lento.sendall(PDF[5:])
        assert lento.makefile("rb").readline().split()[1] == b"200"
        lento.close()
        assert pedir("POST", ruta + "/subir", PDF, **{"X-Portal": "1", "X-Nombre": "b.pdf"})[0] == 200  # ya hay turno
    finally:
        s.shutdown()
        s.server_close()


def test_el_movil_sigue_abierto_solo_si_llega_algo_con_la_clave(tmp_path):
    """Pedir la página con el enlace (que va en claro por la wifi) renovaba los 30 minutos: quien lo hubiera visto lo tenía abierto
    para siempre. Y la página que da el programa dice que el acceso va cifrado, para que sin clave no mande nada."""
    import base64

    from facturas.movil import Movil, Sobre
    from tests.test_movil import FOTO, _pedir, _subida

    m = Movil(tmp_path, host="127.0.0.1")
    direccion, clave = m.abrir()["url"].split("#k=")
    try:
        pedir, ruta = _pedir(direccion), "/" + direccion.split("/", 3)[3]
        m._hasta = 1.0  # como si llevara media hora sin usarse
        estado, pagina = pedir("GET", ruta)
        assert estado == 200 and b"<html data-cifrado" in pagina
        assert pedir("GET", ruta + "/datos")[0] == 200
        assert pedir("POST", ruta + "/subir", _subida(Sobre(), "foto.jpg", FOTO), **{"X-Portal": "1"})[0] == 400  # con otra clave
        assert m._hasta == 1.0  # nada de eso lo alarga
        assert pedir("POST", ruta + "/subir", _subida(Sobre(base64.urlsafe_b64decode(clave + "=")), "foto.jpg", FOTO), **{"X-Portal": "1"})[0] == 200
        assert m._hasta > 1.0
    finally:
        m.cerrar()


def test_la_pagina_del_portal_de_un_despacho_no_va_marcada_como_cifrada(portal):
    _, pedir, ruta, _ = portal  # noqa: F811
    estado, pagina = pedir("GET", ruta)
    assert estado == 200 and b"<html lang" in pagina and b"data-cifrado" not in pagina


def test_un_png_transparente_se_ve_sobre_blanco(tmp_path):
    """Una factura en PNG con el fondo transparente salía con la página negra: ni se veía en la pantalla ni la leía el OCR."""
    import shutil
    import struct
    import subprocess
    import zlib

    from facturas import texto

    if not shutil.which(texto.IMAGEMAGICK):
        pytest.skip("hace falta ImageMagick")

    def trozo(tipo, datos):
        return struct.pack(">I", len(datos)) + tipo + datos + struct.pack(">I", zlib.crc32(tipo + datos))

    ancho, alto = 60, 40  # todo transparente salvo una raya negra: lo que sería la letra
    filas = b"".join(b"\0" + (b"\0\0\0\xff" if y == 20 else b"\0\0\0\0") * ancho for y in range(alto))
    f = tmp_path / "factura.png"
    f.write_bytes(b"\x89PNG\r\n\x1a\n" + trozo(b"IHDR", struct.pack(">IIBBBBB", ancho, alto, 8, 6, 0, 0, 0)) + trozo(b"IDAT", zlib.compress(filas)) + trozo(b"IEND", b""))
    (pagina,) = texto.imagenes(f, tmp_path, alto=40, realzar=False)
    claridad = float(subprocess.run([texto.IMAGEMAGICK, str(pagina), "-format", "%[fx:mean]", "info:"], capture_output=True, text=True, check=True).stdout)
    assert 0.9 < claridad < 1  # blanca, con su raya


# --- Tesorería ---

def test_la_prevision_estira_el_trimestre_con_el_dia_de_hoy_y_el_plazo_es_el_de_inicio(b):  # noqa: F811
    """Con un saldo escrito a primeros de octubre, lo apuntado del 4T se multiplicaba por 92 (450 € de retenciones salían como
    41.400 €); y el plazo del 4T de 2026 salía el sábado 30 de enero, cuando «Inicio» dice el lunes 1 de febrero."""
    from facturas.cuentas import preparar
    from facturas.tesoreria import prevision

    h = b.hoja(2026)
    h["ingresos"] = {"4": [{"fecha": "2026-10-01", "numero": "Z", "hasta": "", "nif": "", "nombre": "", "base": "1000", "tipo": "21", "cuota": "", "retencion": ""}]}
    b.guardar_hoja(2026, h)
    iva = preparar(b, 2026, 4)["modelos"][-1][0]["71"]
    assert iva == 210

    def del_303(saldo_del):
        p = prevision(b, hoy=date(2026, 12, 22), meses=4, a_mano={"saldo": "5.000,00", "fecha": saldo_del})  # hasta febrero: el plazo es el día 1
        return next(x for m in p["meses"] for x in m["impuestos"] if x["texto"] == "Modelo 303 del 4T de 2026")

    esperado = {"fecha": "2027-02-01", "texto": "Modelo 303 del 4T de 2026", "importe": round(210 / (82 / 92), 2), "estimado": True, "como": ""}  # van 82 días de 92
    assert del_303("2026-12-22") == esperado
    assert del_303("2026-10-02") == esperado  # el día del saldo no cambia lo que se debe


def test_una_fecha_que_no_existe_no_se_guarda_en_tesoreria(b, pedir):  # noqa: F811
    """«2026-02-30» se guardaba y la pantalla ya no se abría (500) hasta borrar el fichero a mano."""
    from facturas.tesoreria import prevision

    for mala in ("2026-02-30", "9999-12-01", "0001-01-01", "ayer"):  # la que no existe, y las que existen pero no tienen plazos que calcular
        estado, r = pedir("POST", "/api/tesoreria/guardar", {"saldo": "1.000,00", "fecha": mala, "colchon": ""})
        assert estado == 409 and "no vale" in r["error"] and b.tesoreria.get("fecha", "") == "", mala
        assert pedir("GET", "/api/tesoreria")[0] == 200
    hoy = date.today()
    estado, r = pedir("POST", "/api/tesoreria/guardar", {"saldo": "1.000,00", "fecha": hoy.strftime("%d/%m/%Y"), "colchon": ""})  # sin casilla de fecha
    assert estado == 200 and r["escrito"]["fecha"] == hoy.isoformat() and r["saldo"] == 1000
    for mala in ("2026-02-30", "9999-12-01", "0001-01-01", "2026-12-23"):  # si ya estaba guardada de antes, o es de mañana
        p = prevision(b, hoy=date(2026, 12, 22), a_mano={"saldo": "1.000,00", "fecha": mala})
        assert p["saldo"] is None and "no vale" in p["avisos"][0], mala


# --- Leer con la API: el tope en dólares ---

def test_el_tope_cuenta_lo_cobrado_aunque_falle_la_segunda_lectura(b, monkeypatch):  # noqa: F811
    """Si la segunda lectura de una factura fallaba (un PDF que la API no acepta), se tiraba la primera, ya cobrada, y su coste no
    contaba: con el tope en 0,005 $ se gastaron 0,018 $ y ninguna de las cuarenta facturas quedó leída."""
    pytest.importorskip("anthropic")
    from facturas import leer_claude
    from facturas.lectora import Lectora, Parada, tanda

    def leer(texto, modelo, pdf=None, cliente="", realzar=False, api=None):
        if pdf and (texto or realzar):  # la segunda: viendo la página o, en un escaneo, retocada
            raise ValueError("respuesta rota")
        return {**BUENA, "total": 999}, 0.25  # no cuadra con lo que dice la factura: se relee viendo la página

    monkeypatch.setattr(leer_claude, "leer", leer)
    assert leer_claude.leer_factura("f", "Factura F-0012", "texto", "m") == {"leido": {**BUENA, "total": 999}, "contraste": None, "visto": False, "coste": 0.25}
    assert leer_claude.leer_factura("f", "", "escaneo", "m") == {"leido": {**BUENA, "total": 999}, "contraste": None, "visto": True, "coste": 0.25}
    _facturas(b, "a", "b", "c")
    with pytest.raises(Parada) as p:
        list(tanda(b, list(b.nuevas()), lambda f, texto, origen: leer_claude.leer_factura(f, texto, origen, "m", "Bar", "00000001R"), (ValueError, KeyError), OSError, tope=0.3))
    assert p.value.tope and [f.name for _, f in b.nuevas()] == ["c.pdf"]  # se para al llegar al tope (puede pasarse en lo que cueste una)
    assert {x["fichero"]: x["datos"]["emisor"] for x in b.todas()} == {"a.pdf": "Ejemplo SL", "b.pdf": "Ejemplo SL"} and b.coste_medio() == 0.25
    for mal in (True, False, float("nan"), float("inf")):  # `True` pasaba por un tope de 1 $
        with pytest.raises(ValueError, match="cuánto se puede gastar"):
            Lectora(b, {"api": lambda *a: None}).empezar("api", mal)


# --- Quien solo consulta ---

def test_quien_solo_consulta_ve_los_motivos_de_la_factura(b):  # noqa: F811
    """«Facturas» pide los avisos de lo que hay a la vista con un POST (/api/comprobar), y a quien solo consulta se le contestaba 403:
    veía la factura sin motivos, sin la suma y con el botón vacío. Comprobar no guarda nada; lo demás sigue cerrado."""
    import http.client
    import threading

    from facturas.pantalla import servidor

    uno = meter(b, "uno", {**BUENA, "numero_factura": ""})
    s = servidor(b, 0, persona="luis", solo_ver=True)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        def pedir(ruta, cuerpo):
            c = http.client.HTTPConnection("127.0.0.1", s.server_port)
            c.request("POST", ruta, json.dumps(cuerpo), {"X-Facturas": "1"})
            r = c.getresponse()
            return r.status, json.loads(r.read())

        estado_, r = pedir("/api/comprobar", {"id": uno, "datos": {**BUENA, "numero_factura": ""}})
        assert estado_ == 200 and r["suma"] == 1100 and [a["texto"] for a in r["avisos"]] == ["falta el número de factura"]
        for ruta, cuerpo in (("/api/aprobar", {"id": uno, "datos": BUENA}), ("/api/apartar", {"id": uno}), ("/api/leer", {"releer": True}),
                             ("/api/tesoreria/guardar", {"saldo": "1"})):
            assert pedir(ruta, cuerpo)[0] == 403, ruta
        assert estado(b) == {uno: "revisar"}
    finally:
        s.shutdown()
        s.server_close()


# --- «Paso a paso» en el trimestre ---

def test_un_dato_del_año_con_algo_escrito_no_se_queda_escondido_al_cambiar_de_año(tmp_path):
    """En «paso a paso» los datos del año vacíos se esconden. Al pasar por un año en que uno estaba vacío y volver, se quedaba
    escondido también donde sí tenía algo escrito (las existencias finales, la actividad, el SII)."""
    caso = r"""
    process.on('unhandledRejection', () => {});  // la página de mentira no da datos del trimestre: aquí solo se mira `verDatos`
    const campos = {}, etiquetas = [];
    const campo = n => {
      if (campos[n]) return campos[n];
      const l = { hidden: false, dataset: n === 'capital' ? { sociedad: '' } : {} }, c = { name: n, value: '', closest: () => l, querySelector: () => ({}) };
      l.querySelector = () => c;
      etiquetas.push(l);
      return (campos[n] = c);
    };
    for (const n of ['forma', 'epigrafe', 'existencias_finales', 'actividad', 'capital', 'cifra_negocios', 'cese']) campo(n);
    ids.datos = cosa({ querySelector: s => campo(/name="(\w+)"/.exec(s)[1]),
      querySelectorAll: s => s === 'label' ? etiquetas : s === '[data-sociedad]' ? etiquetas.filter(l => 'sociedad' in l.dataset) : [] });
    const ctx = pagina(GUION, { pedir: async () => ({}), boton: () => cosa(), setInterval() {}, addEventListener() {}, window: cosa(), navigator: cosa() });
    const ver = (año, valores) => {
      for (const c of Object.values(campos)) c.value = valores[c.name] || '';
      vm.runInContext(`PASO = true; todosDatos = false; d = { año: ${año}, opciones_130: [] }; verDatos();`, ctx);
      return Object.fromEntries(['existencias_finales', 'actividad', 'capital', 'cifra_negocios', 'epigrafe'].map(n => [n, !campos[n].closest().hidden]));
    };
    const con = { existencias_finales: '1.200,00', actividad: 'A03' };
    // y el último día del negocio, solo donde se pide: en un trimestre que ya acabó y en el que no hay nada
    const cese = (año, mas) => { vm.runInContext(`d = { año: ${año}, t: 1, opciones_130: [], ingresos: [], presentados: [], ...${JSON.stringify(mas)} }; verDatos();`, ctx); return !campos.cese.closest().hidden; };
    console.log(JSON.stringify([ver(2026, con), ver(2025, {}), ver(2026, con), [cese(2020, {}), cese(2020, { ingresos: [{}] }), cese(2020, { presentados: [1] }), cese(2990, {})]]));
    """
    se_ve = {"existencias_finales": True, "actividad": True, "capital": False, "cifra_negocios": False, "epigrafe": True}
    assert _node(tmp_path, "trimestre.js", caso) == [se_ve, {**se_ve, "existencias_finales": False, "actividad": False}, se_ve, [True, False, False, False]]


def test_lo_cobrado_con_iva_que_no_se_puede_separar_se_guarda_y_no_cuenta(tmp_path):
    """Con el IVA % en blanco, lo escrito en «Cobrado, con IVA» se perdía al salir de la página; y mal escrito o borrado, seguía contando la base de antes."""
    caso = r"""
    process.on('unhandledRejection', () => {});
    const ctx = pagina([GUION.replace('trimestre.js', 'comun.js'), GUION], { setInterval() {}, addEventListener() {}, window: cosa(), navigator: cosa(), localStorage: cosa(),
      sessionStorage: cosa(), document: { addEventListener() {}, getElementById: () => cosa({ dataset: {} }), querySelector: () => cosa(), querySelectorAll: () => [], createElement: () => cosa({ dataset: {} }),
      documentElement: cosa({ dataset: {} }), body: cosa(), activeElement: null, title: '' }, MutationObserver: class { observe() {} }, hayTamano: false }, true);
    vm.runInContext("recortar = () => {}; resta = () => false; PASO = true; d = { sin_iva: [], no_pagada: [] };", ctx);
    const c = Object.fromEntries(['fecha', 'base', 'tipo', 'causa', 'cuota', 'total'].map(k => [k, { value: '', placeholder: '', dataset: k === 'total' ? {} : { k, de: 'sin_iva' } }]));
    ctx.tr = { dataset: {}, querySelector: s => s === '.total' ? c.total : Object.values(c).find(x => x.dataset.k === /data-k="(\w+)"/.exec(s)[1]),
      querySelectorAll: () => Object.values(c).filter(x => x.dataset.k) };
    const pon = (k, v) => { c[k].value = v; vm.runInContext(k === 'total' ? 'deTotal(tr)' : 'calculada(tr)', ctx); return vm.runInContext('JSON.stringify(leerFila(tr))', ctx); };
    console.log(`[${[pon('fecha', '2026-10-17'), pon('total', '530'), pon('tipo', '21'), pon('total', '880,,25'), pon('total', '880,25'), pon('total', '')]}]`);
    """
    _, sin_tipo, con_tipo, mal, bien, borrado = [{k: v for k, v in x.items() if k in ("base", "cuota", "tipo", "total") and v} for x in _node(tmp_path, "trimestre.js", caso)]
    assert sin_tipo == {"total": "530"} and con_tipo == {"base": "438,02", "tipo": "21"}
    assert mal == {"tipo": "21", "total": "880,,25"} and bien == {"base": "727,48", "tipo": "21"} and borrado == {"tipo": "21"}


# --- Pegar de Excel en «Ingresos» y «Gastos sin factura» ---

def test_lo_que_se_pega_de_excel_va_a_su_columna(tmp_path):
    """Se pegaba por orden, contando también las columnas que no se ven: en «paso a paso» el cliente acababa en el número y la base en
    «Hasta el número». Las fechas con el año corto se perdían sin decirlo. Y con los títulos copiados, no valía de nada: ahora mandan ellos."""
    caso = r"""
    process.on('unhandledRejection', () => {});
    const ctx = pagina([GUION.replace('trimestre.js', 'comun.js'), GUION], { setInterval() {}, addEventListener() {}, window: cosa(), navigator: cosa(), localStorage: cosa(),
      sessionStorage: cosa(), document: { addEventListener() {}, getElementById: () => cosa({ dataset: {} }), querySelector: () => cosa(), querySelectorAll: () => [], createElement: () => cosa({ dataset: {} }),
      documentElement: cosa({ dataset: {} }), body: cosa(), activeElement: null, title: '' }, MutationObserver: class { observe() {} }, hayTamano: false }, true);
    vm.runInContext("conCaja = () => false; d = { año: 2026, tipos: { G04: 'Sueldos', G45: 'Cuota de autónomo' } };", ctx);
    const lee = (lista, cols, texto) => { ctx.caso = [lista, cols, texto]; return JSON.parse(vm.runInContext('JSON.stringify(leerPegado(...caso))', ctx)); };
    const todas = ['fecha', 'numero', 'nif', 'nombre', 'base', 'tipo', 'cuota'];
    const completa = (r, antes = '') => { ctx.caso = [r, antes]; return JSON.parse(vm.runInContext('JSON.stringify(completar(...caso))', ctx)); };
    const fechas = ['05/01/2026', '5-1-26', '5.1.2026', '5-ene-26', '05-ene', '5 de enero de 2026', '2026-01-05', '05/01/2026 00:00', '31/06/2026', 'mañana', '12/13/2026', '1.234,56'];
    ctx.fechas = fechas;
    const conIva = (base, iva) => lee('ingresos', todas, `Fecha\tBase\tIVA\n01/02/2026\t${base}\t${iva}`).filas[0];
    console.log(JSON.stringify({
      fechas: JSON.parse(vm.runInContext('JSON.stringify(fechas.map(fechaPegada))', ctx)),
      titulos: lee('ingresos', todas, 'VENTAS\r\nN.º factura\tFecha\tRazón social\tC.I.F.\tBase imponible\t% IVA\tCuota IVA\tTotal\tVencimiento\r\n'
        + 'A-1\t05/01/2026\tTalleres\tB1\t1.000,00 €\t21%\t210,00 €\t1.210,00 €\t05/02/2026\r\nTOTAL\t\t\t\t1.000,00 €\t\t210,00 €\t1.210,00 €\t\r\n'),
      sin_titulos: lee('ingresos', ['fecha', 'nombre', 'base', 'tipo', 'total'], '05/01/2026\tBar Uno\t100,00\t0,21\n06/01/2026\tBar Dos\t-   €\t7 %'),
      iva: [conIva('210,00', '21,00'), conIva('1000', '21,00'), conIva('525', '21'), conIva('100', '10 %')].map(r => 'tipo' in r ? `tipo ${r.tipo}` : `cuota ${r.cuota}`),
      completas: [completa({ base: '100', cuota: '10,00' }), completa({ total: '121,00', cuota: '21,00' }), completa({ base: '50' }, '4'), completa({ base: '33,33', tipo: '21', cuota: '7,01' })],
      por_tipos: lee('ingresos', todas, 'Fecha\tTique\tConcepto\tBase 10%\tIVA 10%\tBase 21%\tIVA 21%\tTotal\n01/02/2026\tZ1\tCaja\t100,00\t10,00\t50,00\t10,50\t170,50\n02/02/2026\tZ2\tCaja\t80,00\t8,00\t\t\t88,00'),
      retencion: lee('ingresos', todas, 'Fecha\tCliente\tBase\tIVA 21%\tIRPF 15%\t% IRPF\tTotal\n01/02/2026\tX\t100\t21,00\t15,00\t15 %\t106,00'),
      de_mas: lee('ingresos', ['fecha', 'numero'], '01/02/2026\tA-1\tse perdía').sobran,
      gastos: lee('otros', ['fecha', 'concepto', 'nombre', 'importe'], 'Fecha\tConcepto\tTipo\tImporte\n30/01/2026\tNómina\tsueldos\t1.500,00\n30/01/2026\tOtra\tRaro\t3'),
    }));
    """
    r = _node(tmp_path, "trimestre.js", caso)
    assert r["fechas"] == ["2026-01-05"] * 8 + [""] * 4
    assert r["titulos"] == {"filas": [{"numero": "A-1", "fecha": "2026-01-05", "nombre": "Talleres", "nif": "B1", "base": "1.000,00 €", "tipo": "21", "cuota": "210,00 €", "total": "1.210,00 €"}],
                            "conTitulos": True, "sobran": ["Vencimiento"], "mal": []}
    assert r["sin_titulos"]["filas"] == [{"fecha": "2026-01-05", "nombre": "Bar Uno", "base": "100,00", "tipo": "21"}, {"fecha": "2026-01-06", "nombre": "Bar Dos", "base": "", "tipo": ""}]
    assert r["sin_titulos"]["mal"] == ["7 %"] and not r["sin_titulos"]["conTitulos"]
    assert r["iva"] == ["cuota 21,00", "tipo 21", "tipo 21", "tipo 10"]  # «IVA» a secas: el tipo o la cuota, según sus cifras
    assert [(x.get("base"), x["tipo"], x.get("cuota", "")) for x in r["completas"]] == [("100", "10", ""), ("100,00", "21", ""), ("50", "4", ""), ("33,33", "21", "7,01")]
    # una base por tipo, en columnas: una línea por cada uno; y la retención, con su porcentaje en el título
    assert [(f["numero"], f["nombre"], f["tipo"], f["base"], f["cuota"]) for f in r["por_tipos"]["filas"]] == [
        ("Z1", "Caja", "10", "100,00", "10,00"), ("Z1", "Caja", "21", "50,00", "10,50"), ("Z2", "Caja", "10", "80,00", "8,00")]
    assert r["retencion"]["filas"] == [{"fecha": "2026-02-01", "nombre": "X", "retencion": "15,00", "tipo": "21", "base": "100", "cuota": "21,00"}]
    assert r["retencion"]["sobran"] == ["% IRPF"] and r["de_mas"] == ["se perdía"]  # lo que no se usa, se dice
    assert [(f["nombre"], f["concepto"], f["importe"]) for f in r["gastos"]["filas"]] == [("Nómina", "G04", "1.500,00"), ("Otra", "", "3")] and r["gastos"]["mal"] == ["Raro"]


# --- «Inicio» ---

def test_inicio_dice_cada_modelo_por_su_nombre_y_los_dias_de_aqui(tmp_path):
    """Salía «Modelo 131 (undefined)», «Modelo 349 (undefined): nada apuntado» habiendo operaciones con la UE, «1 cosas que impiden
    presentarlo» y, de madrugada, «quedan 1 días» el mismo día del plazo (los días se contaban con la fecha de Greenwich)."""
    caso = r"""
    const plazo = (fecha, mas) => ({ fecha, año: 2026, t: 2, modelos: ['303', '131', '111', '349', '999'], importes: [['303', 210], ['131', 0]], enlace: '/trimestre#2026/2', presentado: false, ...mas });
    const AHORA = Date.parse('2026-07-19T22:30:00Z');  // en Madrid, las 00:30 del 20 de julio
    class Reloj extends Date { constructor(...a) { super(...(a.length ? a : [AHORA])); } static now() { return AHORA; } }
    const sale = {};
    for (const [caso, hoy] of [['conHoy', '2026-07-20'], ['sinHoy', undefined]]) {
      dichos.length = 0;
      pagina(GUION, { Date: Reloj, pedir: async () => ({ ok: true, negocio: 'Bar', hoy, nota: '', pendiente: [],
        plazos: [plazo('2026-07-20', { antes: 1, operadores_349: 2 }), plazo('2026-07-21', { antes: 2, operadores_349: 1 }), plazo('2026-07-27', {})] }) });
      await espera(30);
      sale[caso] = dichos.filter(t => /Modelo (131|349|999)|empresa|impide|\(vence|\(queda/.test(t));
      sale[caso + 'Raro'] = dichos.filter(t => /undefined|NaN|1 cosas|1 días/.test(t));
    }
    console.log(JSON.stringify(sale));
    """
    r = _node(tmp_path, "resumen.js", caso, TZ="Europe/Madrid")
    assert r["conHoy"] == r["sinHoy"] and r["conHoyRaro"] == r["sinHoyRaro"] == []
    assert r["conHoy"] == ["(vence hoy)", "Modelo 131 (IRPF, módulos): ", "Modelo 349 (operaciones con la UE): ", "2 empresas de la UE", "Modelo 999: ",
                           "Una cosa impide presentarlo: mírala en el trimestre.",
                           "(vence mañana)", "Modelo 131 (IRPF, módulos): ", "Modelo 349 (operaciones con la UE): ", "una empresa de la UE", "Modelo 999: ",
                           "2 cosas que impiden presentarlo: míralas en el trimestre.",
                           "(quedan 7 días)", "Modelo 131 (IRPF, módulos): ", "Modelo 349 (operaciones con la UE): ", "Modelo 999: "]


def test_el_390_no_parece_otro_pago_y_lo_que_se_puede_marcar_no_parece_hecho(tmp_path):
    """«Modelo 390: resultado del año, 838,00 € a ingresar», con fecha límite, parecía otro pago; y «Ya está presentado», debajo de uno que sí lo estaba, uno hecho."""
    caso = r"""
    pagina(GUION, { pedir: async () => ({ ok: true, negocio: 'Bar', hoy: '2027-01-12', nota: '', pendiente: [], vencidos: [], plazos: [
      { fecha: '2027-02-01', año: 2026, t: 4, modelos: ['303', '390'], importes: [['303', 210], ['390', 838]], enlace: '/trimestre#2026/4' },
      { fecha: '2027-02-01', año: 2026, t: 0, modelos: ['190', '180'], importes: [['190', 2], ['180', 1]], cuantos: true, aparte: { 190: '190', 180: '180' }, hechos: ['190'], faltan: ['180'], enlace: '/anual#2026/m190' }] }) });
    await espera(30);
    console.log(JSON.stringify(dichos.filter(t => /390|informativo|210|Marcar|la marca|presentado|Faltan|todo está/.test(t))));
    """
    r = _node(tmp_path, "resumen.js", caso)
    assert r == ["210 € a pagar", "Modelo 390 (resumen del IVA): ", "informativo, no se paga nada (el año suma 838 €)", " · presentado", "Quitar la marca", "Marcar como presentado",
                 "Faltan datos para su fichero. "]


def test_ningun_boton_para_decir_que_algo_esta_hecho_se_lee_como_si_ya_constara():
    """En «Corregir lo presentado» (del trimestre, del año y del impuesto de una sociedad) los botones decían «Ya está presentada», «Ya está cambiado»…"""
    import re

    from facturas.lanzador import WEB

    for f in ("resumen.js", "decidir.js", "trimestre.js", "anual.js", "contabilidad.js"):
        guion = (WEB / f).read_text()
        assert not re.search(r"'Ya está (?:presentad|cambiad|rectificad|dad)", guion), f
        assert f in ("resumen.js", "decidir.js") or re.search(r"'Ya (?:lo|la) he (?:presentado|cambiado)'|'Ya he presentado la rectificativa'", guion), f


def test_todo_esta_al_dia_solo_si_no_queda_nada(tmp_path):
    """Salía «Nada: todo está al día.» al lado de tres trimestres vencidos, de cinco modelos que vencían ese día y de «5 para decidir (1 antes de presentar)»."""
    caso = r"""
    const plazo = { fecha: '2027-02-20', año: 2027, t: 1, modelos: ['303'], importes: [], enlace: '/x', presentado: false }, vence = { texto: 'El 1T…', llano: 'Presenta…', aparte: [], enlace: '/x' };
    const sale = [];
    for (const [mas, cosas] of [[{}, []], [{ plazos: [plazo] }, []], [{ plazos: [{ ...plazo, presentado: true }] }, []], [{ vencidos: [vence] }, []], [{ mercantiles: [{ que: 'Aprobar', año: 2026, fecha: '2027-02-20' }] }, []],
      [{ plazos: [plazo] }, [{ tipo: 'aviso', gravedad: 'antes' }, { tipo: 'plazo', gravedad: 'ojo' }]], [{}, [{ tipo: 'aviso', gravedad: 'ojo' }]], [{ pendiente: [{ n: 2, texto: 'cargos', enlace: '/banco' }] }, []]]) {
      dichos.length = 0;
      ids.paso = cosa({ hidden: true });
      pagina(GUION, { fetch: async () => ({ ok: true, json: async () => ({ cosas, graves: 0 }) }), cuantos: (n, q) => `${n} ${q}`,
        pedir: async () => ({ ok: true, negocio: 'Bar', hoy: '2027-02-01', nota: '', pendiente: [], vencidos: [], plazos: [], ...mas }) });
      await espera(30);
      sale.push(dichos.filter(t => /^Nada(:| más)/.test(t)).at(-1) || '');
    }
    console.log(JSON.stringify(sale));
    """
    toca, espera = "Nada más: solo lo que toca presentar.", "Nada más en las pantallas: lo que falta está en «Para decidir»."
    bien = "Nada: todo está al día."
    assert _node(tmp_path, "resumen.js", caso) == [bien, toca, bien, toca, toca, espera, bien, ""]


def test_lo_vencido_tambien_sin_jerga(b, pedir, monkeypatch):  # noqa: F811
    """En «Sencillo», «Inicio» decía «El 1T, el 2T y el 3T de 2026 vencieron…», y «Para decidir», lo mismo con palabras de todos los días."""
    from facturas import resumen
    from facturas.para_decidir import ver as para_decidir
    from test_limites import apunta

    for mes in (2, 5):
        apunta(b, 2026, "ingresos", mes, base="1000", tipo="21")
    hoy, de_verdad = date(2026, 8, 3), resumen.ver
    monkeypatch.setattr(resumen, "ver", lambda b, hoy=None: de_verdad(b, hoy=hoy or date(2026, 8, 3)))
    (v,) = pedir("GET", "/api/resumen")[1]["vencidos"]
    assert v["texto"].startswith("El 1T y el 2T de 2026 vencieron") and v["llano"].startswith("Presenta lo de enero a junio de 2026. Los plazos acabaron (el último, el 20 de julio)")
    (c,) = [c for c in para_decidir(b, hoy)["cosas"] if c.get("vencido")]
    assert v["llano"] == f"{c['llano']}. {c['explica']}"


def test_paso_a_paso_dice_lo_que_marca_y_se_deshace(tmp_path):
    """«Ya lo presenté» marcaba el 190 y el 180 al primer clic, sin decir nada, y «Ver todo lo demás» enseñaba los plazos y lo pendiente vacíos: no se podía quitar."""
    caso = r"""
    const mandado = [], nodos = {}, plazos = [{ fecha: '2027-02-01', año: 2026, t: 0, modelos: ['190'], importes: [['190', 2]], cuantos: true, aparte: { 190: '190' }, hechos: ['190'], enlace: '/x' }];
    const inicio = { ok: true, hoy: '2027-01-12', nota: 'Si el último día es festivo…', vencidos: [], plazos, pendiente: [], marcados: [{ año: 2026, clave: '190', texto: '190 de 2026', cuando: '2027-01-12' }] };
    const pasos = { ok: true, negocio: 'Bar', pasos: [], luego: [], para_saber: [], proximo: { dia: '1 de febrero', dias: 20, dicho: '', enlace: '/x', cargos: [], marcar: { año: 2026, claves: ['190', '180'] } } };
    pagina(GUION, { perfil: async () => ({ nivel: 'paso', modelos_llanos: {} }), seguidos: xs => xs.join(' y '), cuantos: (n, q) => `${n} ${q}`,
      nodo: (tipo, texto) => { const n = cosa({ hidden: false }); if (texto) { dichos.push(texto); nodos[texto] = n; } return n; },
      pedir: async (ruta, cuerpo) => { mandado.push(cuerpo ? `${ruta} ${cuerpo.claves} ${cuerpo.si}` : ruta); return ruta === 'pasos' ? pasos : inicio; } });
    await espera(30);
    await nodos['Ya lo presenté'].onclick();
    const dice = dichos.find(t => t.startsWith('Marcados'));
    dichos.length = 0;
    await nodos['Ver todo lo demás (lo ya marcado como presentado, copias, entrega de los datos, nombre y NIF)'].onclick();
    const vacio = !dichos.some(t => t.startsWith('Modelo 190')) || !dichos.some(t => t.startsWith('Nada'));
    await nodos.Deshacer.onclick();
    console.log(JSON.stringify({ dice, vacio, mandado: mandado.filter(x => !/^(copias|negocio|conservar)/.test(x)) }));
    """
    assert _node(tmp_path, "resumen.js", caso) == {"dice": "Marcados como presentados: el 190 y el 180. ", "vacio": False,
                                                   "mandado": ["pasos", "presentado 190,180 true", "pasos", "resumen", "presentado 190,180 false", "pasos"]}


def test_la_tarjeta_dice_que_no_sale_nada_y_lo_que_vence_el_mismo_dia(tmp_path):
    """Con el 303 a cero y un pago de la sociedad ese mismo día ponía «Después, unos 1.800,00 € el mismo día»."""
    caso = r"""
    process.on('unhandledRejection', () => {});
    ids.resumen = cosa({ classList: { contains: () => false } });
    const proximo = { dia: '20 de abril', dias: 10, dicho: 'Son los impuestos.', a_pagar: 0, a_favor: 0, con_cifras: true, a_cero: 'igual', impiden: 0, falta: '', domiciliar: '', cargos: [], marcar: null,
      despues: { a_pagar: 1800, dia: '20 de abril', mismo: true }, enlace: '/x' }, sale = [];
    for (const x of [proximo, { ...proximo, a_cero: 'nada', despues: null }, { ...proximo, impiden: 1 }, { ...proximo, a_pagar: 5, a_cero: '', despues: { a_pagar: 7, dia: '1 de mayo', mismo: false } }]) {
      const trozos = [];
      pagina(GUION, { perfil: async () => ({ nivel: 'paso' }), pedir: async ruta => ruta === 'pasos' ? { ok: true, negocio: 'Bar', proximo: x, pasos: [], luego: [], para_saber: [], para_saber_donde: [] } : { ok: true },
        nodo: (tipo, texto) => { const n = cosa({ textContent: texto || '' }); n.append = (...xs) => { if (tipo === 'p') trozos.push(...xs.map(y => typeof y === 'string' ? y : y.textContent)); }; return n; } });
      await espera(40);
      sale.push(trozos.join(''));
    }
    console.log(JSON.stringify(sale));
    """
    cero, nada, impide, paga = _node(tmp_path, "resumen.js", caso)
    assert "Son los impuestos. De momento no sale nada que pagar, pero se presenta igual. Además, unos 1800 € el mismo día. " in cero
    assert "De momento no sale nada que pagar. " in nada and "De momento" not in impide and "faltan cosas por arreglar" in impide
    assert "De momento" not in paga and "Y otros 7 € hasta el 1 de mayo. " in paga


def test_el_nombre_para_hacienda_en_dos_casillas(tmp_path):
    """Una sola casilla, con el nombre del negocio ya puesto, admitía «Lola Núñez» sin decir que faltaba la coma: ningún fichero salía."""
    caso = r"""
    process.on('unhandledRejection', () => {});
    const casillas = { apellidos: { value: '' }, nombre: { value: '' } };
    ids.declarante = cosa({ querySelector: s => casillas[/data-parte="(\w+)"/.exec(s)?.[1]] || cosa() });
    const ctx = pagina(GUION, { ResizeObserver: class { observe() {} }, window: cosa() });
    const nombre = (antes, apellidos, suyo) => { casillas.apellidos.value = apellidos; casillas.nombre.value = suyo; ctx.antes = antes; return vm.runInContext('d = { declarante: { nombre: antes } }; elNombre()', ctx); };
    console.log(JSON.stringify({ parte: ['Núñez García, Lola', 'Peluquería Lola Núñez', 'Núñez,', ''].map(x => { ctx.x = x; return vm.runInContext('partido(x)', ctx); }),
      junta: [nombre('Peluquería', ' Núñez García', 'Lola '), nombre('Peluquería', '', ''), nombre('Núñez, Lola', '', ''), nombre('Peluquería', 'Núñez, García', '')] }));
    """
    assert _node(tmp_path, "anual.js", caso) == {"parte": [["Núñez García", "Lola"], ["", ""], ["Núñez", ""], ["", ""]],
                                                 "junta": ["Núñez García, Lola", "Peluquería", "", "Núñez  García, "]}


def test_en_el_año_tambien_se_quita_una_marca(tmp_path):
    """Marcado el 190 por error, «Año» solo mandaba a «Corregir lo presentado», que en esa página, sin nada que corregir, se llama de otra manera."""
    caso = r"""
    process.on('unhandledRejection', () => {});
    const mandado = [], nodos = {};
    const ctx = pagina(GUION, { ResizeObserver: class { observe() {} }, window: cosa(), seguidos: xs => xs.join(' y '),
      nodo: (tipo, texto) => { const n = cosa({ hidden: false }); if (texto) { dichos.push(texto); nodos[texto] = n; } return n; },
      pedir: async (ruta, cuerpo) => { mandado.push(cuerpo ? `${ruta} ${cuerpo.claves} ${cuerpo.si}` : ruta); return { ok: true }; } });
    await espera(30);  // lo que pide la página al abrirse
    ctx.año = { año: 2026, sustituir: [{ modelo: '190', dia: '2027-01-12', dicho: 'el 190', filas: [], hechos: [], pasos: {}, numero: '' }] };
    vm.runInContext('d = año; pintarCorregir()', ctx);
    mandado.length = 0;
    nodos['quita la marca'].onclick({ target: cosa() });
    await espera(30);
    console.log(JSON.stringify({ enlace: Boolean(nodos['«Lo del año, presentado»']), otro: Boolean(nodos['«Corregir lo presentado»']), mandado }));
    """
    assert _node(tmp_path, "anual.js", caso) == {"enlace": True, "otro": False, "mandado": ["presentado 190 false", "anual/2026"]}


def test_lo_que_falta_para_un_fichero_ya_presentado_no_se_pide(tmp_path):
    """Con el 347 presentado seguía en amarillo «Falta la provincia de…»: solo hace falta si hay que hacer otro fichero, porque algo ha cambiado."""
    caso = r"""
    process.on('unhandledRejection', () => {});
    const ctx = pagina(GUION, { ResizeObserver: class { observe() {} }, window: cosa() });
    const dice = sustituir => { dichos.length = 0; ctx.s = sustituir;
      vm.runInContext("d = { declarante: { nombre: 'Bar' }, falta_nombre: true, errores_347: ['Falta la provincia'], sustituir: s }; pintarFaltas('347')", ctx); return dichos.length; };
    console.log(JSON.stringify([dice([]), dice([{ modelo: '190', filas: [] }]), dice([{ modelo: '347', filas: [] }]), dice([{ modelo: '347', filas: [1] }])]));
    """
    assert _node(tmp_path, "anual.js", caso) == [2, 2, 0, 2]


def test_lo_que_se_escribe_mientras_se_guarda_no_se_pierde(tmp_path):
    """En «Año», la respuesta de guardar el teléfono llegaba con el contacto ya escrito en la casilla de al lado, lo dejaba en blanco y así se guardaba."""
    caso = r"""
    process.on('unhandledRejection', () => {});
    const telefono = { name: 'telefono', value: '600' }, contacto = { name: 'contacto', value: 'Marta' };
    ids.declarante = cosa({ querySelectorAll: s => s === 'input[name]' ? [telefono, contacto] : [] });
    const ctx = pagina(GUION, { ResizeObserver: class { observe() {} }, window: cosa() });
    ctx.llega = { declarante: { nombre: 'Uno, Dos', telefono: '600', contacto: '' }, terceros: [], perceptores: [] };
    const pintar = sucio => { vm.runInContext(`d = llega; sucioTerceros = ${sucio}; pintarTerceros()`, ctx); return contacto.value; };
    console.log(JSON.stringify([pintar(true), pintar(false)]));
    """
    assert _node(tmp_path, "anual.js", caso) == ["Marta", ""]


def test_inicio_dice_con_cuantas_empresas_de_la_ue(b):  # noqa: F811
    """El 349 no tiene importe: «Inicio» decía «nada apuntado» justo cuando salía por haber operaciones."""
    from facturas import resumen

    def del_4t():
        return next(x for x in resumen.ver(b, date(2026, 12, 22))["plazos"] if x["t"] == 4 and x["año"] == 2026)

    assert "349" not in del_4t()["modelos"] and "operadores_349" not in del_4t()
    ue = {**BUENA, "emisor": "Anuncios Inventados Ltd", "nif_emisor": "IE1234567FA", "numero_factura": "U-1", "fecha": "2026-11-05",
          "iva": [{"tipo": 0, "base": 40, "cuota": 0}], "total": 40}
    b.decidir(meter(b, "ue", ue), "aprobada", ue)  # una compra a una empresa de Irlanda
    assert del_4t()["modelos"][-1] == "349" and del_4t()["operadores_349"] == 1
    # a quien se le venden bienes y se le hacen servicios sale en dos claves, y es una empresa
    from types import SimpleNamespace

    m = SimpleNamespace(operadores=["E FR11123456782", "S FR11123456782"], rectificaciones={"E DE100000008 2026-1T": {"quien": "E DE100000008"}}, sin_saber=[("S DE100000008", {})])
    assert resumen._empresas(m) == 2


def test_el_tope_diario_del_portal_cuenta_tambien_de_madrugada(b, monkeypatch):  # noqa: F811
    """El tope de ficheros al día comparaba el día de aquí con el de Greenwich con que se apunta cada subida: entre las doce y la una
    (las dos en verano) no coincidían y no contaba nada (260 de 260 admitidos)."""
    from facturas import portal as del_portal

    class Hoy(date):
        @classmethod
        def today(cls):
            return cls(2026, 12, 22)  # aquí ya es 22…

    monkeypatch.setattr(del_portal, "date", Hoy)
    monkeypatch.setattr(del_portal, "_ahora", lambda: "2026-12-21T23:30:00+00:00")  # …y en Greenwich todavía 21
    monkeypatch.setattr(del_portal, "AL_DIA", 3)
    p = del_portal.Portal(b)
    for n in range(3):
        p.subir(f"factura {n}.pdf", PDF)
    with pytest.raises(del_portal.NoVale, match="muchos ficheros"):
        p.subir("otra.pdf", PDF)


# --- «Para decidir» y «paso a paso» ---

def test_un_año_sin_reglas_no_tumba_para_decidir(b):  # noqa: F811
    """El primer día en que asomaba un plazo de un año cuyas reglas aún no están en el programa (el 5 de febrero de 2028, con el 1T),
    «Para decidir» y el inicio de «paso a paso» daban un fallo del programa en vez de abrirse."""
    from facturas import para_decidir, pasos
    from facturas.trimestre import AÑOS

    año = max(AÑOS) + 1
    for hoy in (date(año, 2, 4), date(año, 2, 5), date(año, 6, 1)):
        cola = para_decidir.ver(b, hoy)
        sin_reglas = [c for c in cola["cosas"] if c["tipo"] == "plazo" and c.get("año") == año]
        assert all("todavía no están" in c["motivos"][0] for c in sin_reglas) and (sin_reglas or hoy.day == 4)
        assert pasos.ver(b, hoy)["hoy"] == hoy.isoformat()


def test_un_trimestre_vencido_sin_presentar_sale_en_para_decidir_y_en_paso_a_paso(b):  # noqa: F811
    """Un trimestre con cosas apuntadas cuyo plazo ya pasó y que no consta como presentado solo se veía en el tablero del despacho:
    quien lleva sus cuentas no se enteraba."""
    from facturas import para_decidir, pasos
    from facturas.cuentas import presentar

    verano = {**BUENA, "fecha": "2026-08-10"}
    b.decidir(meter(b, "verano", verano), "aprobada", verano)
    hoy = date(2026, 12, 22)
    (cosa,) = [c for c in para_decidir.ver(b, hoy)["cosas"] if c.get("vencido")]
    assert (cosa["id"], cosa["tipo"], cosa["gravedad"], cosa["fecha"], cosa["enlace"]) == ("vencido:2026-3", "plazo", "antes", "2026-10-20", "/trimestre#2026/3")
    assert "3T de 2026 venció" in cosa["titulo"]
    p = pasos.ver(b, hoy)
    (paso,) = [x for x in p["pasos"] if x["tipo"] == "vencido"]
    assert paso["titulo"] == "Presenta lo de julio a septiembre de 2026" and "20 de octubre" in paso["detalle"] and paso["grave"] and paso["boton"] == "Verlo"
    assert p["proximo"]["fecha"] == "2027-02-01" and p["proximo"]["dias"] == 41  # lo próximo sigue siendo lo que viene, no lo que ya pasó
    presentar(b, 2026, 3)
    assert not [c for c in para_decidir.ver(b, hoy)["cosas"] if c.get("vencido")] and not [x for x in pasos.ver(b, hoy)["pasos"] if x["tipo"] == "vencido"]


def test_una_descarga_cortada_se_dice_y_no_se_queda_descargando(monkeypatch):
    """Si Ollama se cerraba a medio trozo, la pantalla se quedaba «descargando» para siempre; si se cerraba entre dos trozos, la
    descarga «acababa» sin decir nada y el modelo no estaba."""
    import http.client
    import io

    from facturas import lectora

    class A_medias(io.BytesIO):
        def __iter__(self):
            while linea := self.readline():
                yield linea
            raise http.client.IncompleteRead(b"")

    trozo = json.dumps({"status": "pulling", "digest": "a", "total": 1000, "completed": 400}).encode() + b"\n"
    for respuesta in (A_medias(trozo), io.BytesIO(trozo)):
        monkeypatch.setattr(lectora, "_ollama", lambda ruta, cuerpo=None, espera=3, r=respuesta: r)
        bajada = lectora.Descarga()
        bajada.empezar("m")
        bajada.esperar(10)
        v = bajada.ver()
        assert not v["bajando"] and "se ha cortado" in v["error"] and v["hecho"] == 400
    monkeypatch.setattr(lectora, "_ollama", lambda ruta, cuerpo=None, espera=3: io.BytesIO(trozo + b'{"status": "success"}\n'))
    bajada = lectora.Descarga()
    bajada.empezar("m")
    bajada.esperar(10)
    assert bajada.ver() == {"bajando": False, "hecho": 400, "total": 1000, "error": "", "modelo": "m"}


def test_dos_que_leen_a_la_vez_la_misma_carpeta(b):  # noqa: F811
    """Dos ventanas con la misma carpeta (o la pantalla y la orden `leer`) leyendo a la vez leían cada factura dos veces (con la API,
    pagándola dos veces) y la segunda se paraba «por un fallo del programa» al guardar lo que la primera ya había guardado."""
    from facturas.bandeja import Bandeja
    from facturas.lectora import SIN_LEER, Parada, tanda

    _facturas(b, "a", "b", "c")
    leidas = []

    def lectura(f, texto, origen):
        leidas.append(f.name)
        return {**SIN_LEER, "leido": BUENA}

    otra, lista = Bandeja(b.carpeta), list(b.nuevas())  # la otra ventana, con la misma carpeta y la misma lista de lo que falta
    una = tanda(b, lista, lectura, (), ())
    assert next(una)[0].name == "a.pdf"  # la primera ya va por la segunda factura…
    with pytest.raises(Parada, match="Ya se están leyendo"):
        list(tanda(otra, lista, lectura, (), ()))  # …y a la otra se le dice, sin leer nada
    assert [f.name for f, _, _ in una] == ["b.pdf", "c.pdf"] and leidas == ["a.pdf", "b.pdf", "c.pdf"]
    assert list(tanda(otra, lista, lectura, (), ())) == [] and len(leidas) == 3  # con el turno libre y la lista vieja: ya están todas
    assert len(b.todas()) == 3


def test_donde_no_hay_cerrojos_lo_que_guarda_otro_no_para_la_tanda(b, monkeypatch):  # noqa: F811
    """En una carpeta donde el sistema no da cerrojos (algunas de red) no hay turno que valga: se lee como antes, y si otro guarda la
    factura mientras se lee, vale la suya y se sigue con las demás."""
    import errno

    from facturas import lectora, privado

    def sin_cerrojos(*a):
        raise OSError(errno.ENOLCK, "No locks available")

    if privado.fcntl:
        monkeypatch.setattr(privado.fcntl, "flock", sin_cerrojos)
    _facturas(b, "a", "b")
    lista = list(b.nuevas())

    def lectura(f, texto, origen):
        if f.name == "a.pdf":  # mientras se lee, la guarda otro
            b.guardar(lista[0][0], f, texto, {**lectora.SIN_LEER, "leido": BUENA, "escaneo": False})
        return {**lectora.SIN_LEER, "leido": BUENA, "coste": 0.01}

    assert [(f.name, coste, fallo) for f, coste, fallo in lectora.tanda(b, lista, lectura, (), ())] == [("a.pdf", 0.01, None), ("b.pdf", 0.01, None)]
    assert len(b.todas()) == 2


def test_lo_sin_leer_no_resume_toda_la_carpeta_cada_vez(b, monkeypatch):  # noqa: F811
    """Contar lo que hay sin leer rehacía el SHA-256 de todos los ficheros de la carpeta (y cargaba todas las lecturas por cada uno
    nuevo); la pantalla lo pregunta cada pocos segundos."""
    import hashlib
    import os
    import time

    from facturas import bandeja

    class Cuenta:
        n = 0

        @staticmethod
        def sha256(datos):
            Cuenta.n += 1
            return hashlib.sha256(datos)

    monkeypatch.setattr(bandeja, "hashlib", Cuenta)

    def contar():
        Cuenta.n = 0
        return [f.name for _, f in b.nuevas()], Cuenta.n

    def de_hace_un_rato(nombre, segundos=60):  # lo recién cambiado no se da por visto
        cuando = time.time() - segundos
        os.utime(b.carpeta / nombre, (cuando, cuando))

    _facturas(b, "a", "b", "c")
    for n in ("a.pdf", "b.pdf", "c.pdf"):
        de_hace_un_rato(n)
    assert contar() == (["a.pdf", "b.pdf", "c.pdf"], 3)  # la primera vez, todos
    assert contar() == (["a.pdf", "b.pdf", "c.pdf"], 0)  # y mientras no cambien, ninguno
    assert [i for i, _ in b.nuevas()] == [hashlib.sha256((b.carpeta / n).read_bytes()).hexdigest()[:24] for n in ("a.pdf", "b.pdf", "c.pdf")]
    (i, f), *_ = b.nuevas()
    b.guardar(i, f, "", {"leido": None, "contraste": None, "visto": False, "coste": 0, "escaneo": False})
    assert contar() == (["b.pdf", "c.pdf"], 0)  # lo ya leído deja de contar sin volver a abrir nada
    (b.carpeta / "b.pdf").write_bytes(PDF + b"otra cosa")
    de_hace_un_rato("b.pdf", 30)
    assert contar() == (["b.pdf", "c.pdf"], 1)  # el que cambia, sí
    if os.name == "posix":  # otro contenido con el mismo tamaño y la misma fecha (una copia que las conserva): lo delata la del sistema
        time.sleep(0.05)
        f = b.carpeta / "c.pdf"
        antes, viejo = f.stat(), f.read_bytes()
        f.write_bytes(viejo[:-1] + b"#")
        os.utime(f, ns=(antes.st_atime_ns, antes.st_mtime_ns))
        assert (f.stat().st_size, f.stat().st_mtime_ns) == (antes.st_size, antes.st_mtime_ns) and contar()[1] == 1
    _facturas(b, "d")  # acaba de llegar: puede estar escribiéndose todavía, y no se da por vista
    assert contar()[1] == 1 and contar()[1] == 1
    (b.carpeta / "c.pdf").unlink()
    assert contar()[0] == ["b.pdf", "d.pdf"] and set(bandeja._RESUMENES[b.carpeta]) == {"a.pdf", "b.pdf"}  # y lo borrado se olvida


# --- La puerta del programa ---

def test_la_puerta_se_abre_y_lo_dice_si_el_fichero_del_despacho_esta_roto(tmp_path):
    """Con el fichero del despacho escrito a mano con una coma de más (o cortado, o vacío), el servidor de la puerta no contestaba y la
    página se quedaba en blanco."""
    import http.client
    import threading

    from facturas.lanzador import Lanzador, servidor

    fichero = tmp_path / "conf" / "despacho.json"
    lz = Lanzador(fichero, abrir_pantalla=lambda *a: 9001)
    lz.abrir(tmp_path / "bar", "Bar", "00000001R", nueva=True)
    lz.despacho.alta("bar", tmp_path / "bar")
    assert [c["clave"] for c in lz.ver()["clientes"]] == ["bar"] and not lz.ver().get("aviso")
    bueno = fichero.read_text()
    s = servidor(lz, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        for roto in (bueno.rstrip()[:-1] + ",}", bueno[: len(bueno) // 2], "", "{}", "[]", '{"clientes": {"bar": "x"}}'):
            fichero.write_text(roto)
            c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=10)
            c.request("GET", "/api/lanzador")
            r = c.getresponse()
            v = json.loads(r.read())
            assert r.status == 200 and v["clientes"] == [] and not v["preguntar_nivel"]
            assert "no se puede leer" in v["aviso"] and str(fichero) in v["aviso"]
            assert lz.revision() == {"clientes": []}
            # sin él no se sabe de quién es cada carpeta ni quién puede cambiarla: no se abre ni se empieza ninguna
            with pytest.raises(ValueError, match="no se puede leer"):
                lz.abrir(tmp_path / "bar")
            with pytest.raises(ValueError, match="no se puede leer"):
                lz.abrir(tmp_path / "nuevo", "Nuevo", "00000004G", nueva=True)
            assert not (tmp_path / "nuevo").exists()
        fichero.write_text(bueno)
        lz.abrir(tmp_path / "otro", "Otro Bar", "00000003A", nueva=True)  # con despacho, entra en su lista
        # los datos de un cliente, cortados: ni en blanco ni sin la lista de los demás (antes, por uno solo, no salía ninguno)
        for cortado in ('{"nom', "[]", b"\xff\xfe"):
            destino = tmp_path / "bar" / ".facturas" / "negocio.json"
            destino.write_bytes(cortado) if isinstance(cortado, bytes) else destino.write_text(cortado)
            v = lz.ver()
            assert [(c["clave"], c["nombre"]) for c in v["clientes"]] == [("bar", ""), ("otro-bar", "Otro Bar")] and not v["aviso"]
            filas = {c["clave"]: c for c in lz.revision()["clientes"]}
            assert "negocio.json" in filas["bar"]["error"] and "están estropeados" in filas["bar"]["error"] and "error" not in filas["otro-bar"]  # y se dice en el suyo
            assert [(c["clave"], c["roto"]) for c in lz.despacho.clientes()] == [("bar", True), ("otro-bar", False)]
            with pytest.raises(recuperar.Estropeada, match="negocio.json"):  # y al abrirla se dice aquí, no con el error de JSON en inglés
                lz.abrir(tmp_path / "bar")
    finally:
        s.shutdown()
        s.server_close()


def test_la_pagina_de_la_puerta_no_se_queda_en_blanco(tmp_path):
    """Si la puerta no recibía sus datos, la página se quedaba vacía y sin decir nada; y lo que el servidor avise tiene que verse."""
    caso = r"""
    const documento = () => ({ getElementById: id => ids[id] || (ids[id] = cosa({ hidden: false, children: [], dataset: {} })), createElement: () => cosa(), querySelectorAll: () => [], addEventListener() {} });
    const puerta = { clientes: [], usuarios: [], recientes: [], novedades: [], version: '1', caducidad: '', preguntar_nivel: false, aviso: '', raiz: '/casa/Asiento', sep: '/' };
    const sale = {};
    for (const [cual, fetch] of [['bien', async () => ({ ok: true, json: async () => puerta })],
      ['roto', async () => ({ ok: true, json: async () => ({ ...puerta, aviso: 'El fichero del despacho no se puede leer.' }) })],
      ['caido', async () => { throw new TypeError('fetch failed'); }],
      ['fallo', async () => ({ ok: false, status: 500, json: async () => ({ error: 'x' }) })]]) {
      dichos.length = 0;
      pagina(GUION, { document: documento(), navigator: { platform: 'Linux' }, fetch }, true);
      await espera(30);
      sale[cual] = dichos.filter(t => /no se puede|No se pueden|no responde|No se ha podido/.test(t));
    }
    console.log(JSON.stringify(sale));
    """
    sale = _node(tmp_path, "lanzador.js", caso)
    assert sale["bien"] == [] and sale["roto"] == ["No se pueden leer los clientes del despacho", "El fichero del despacho no se puede leer."]
    assert sale["caido"] == sale["fallo"] == ["No se ha podido abrir", "El programa no responde o ha fallado. Comprueba que sigue abierto y recarga la página."]


def test_lo_que_manda_el_cliente_se_lee_en_facturas_y_no_en_un_terminal(tmp_path):
    """La página del portal, en la pantalla del despacho, mandaba a leer lo que llega con una orden del terminal; se lee con la barra de
    «Facturas». Y sin nada que leer, su caja no se queda vacía a la vista."""
    caso = r"""
    const d = { negocio: 'Bar', activo: false, base: '', enlace: '', sugerencias: [], mensaje: '', resueltas: 0, peticiones: [], subidas: [] };
    const sale = {};
    for (const n of [0, 1, 3]) {
      dichos.length = 0;
      pagina(GUION, { pedir: async () => ({ ...d, sin_leer: n }) });
      await espera(20);
      sale[n] = { dicho: dichos.filter(t => /sin leer|Leerl|python/.test(t)).sort(), escondido: ids['sin-leer'].hidden };
    }
    console.log(JSON.stringify(sale));
    """
    assert _node(tmp_path, "portal.js", caso) == {
        "0": {"dicho": [], "escondido": True},
        "1": {"dicho": ["Hay una factura en la carpeta sin leer. ", "Leerla en «Facturas»"], "escondido": False},
        "3": {"dicho": ["Hay 3 facturas en la carpeta sin leer. ", "Leerlas en «Facturas»"], "escondido": False}}


def test_una_sola_cosa_pendiente_se_dice_en_singular(b):  # noqa: F811
    """«Inicio» decía «1 facturas recibidas por revisar», y el aviso de que la versión caduca, con un «1» delante. `texto` sigue igual
    (es la clave con que la buscan `revision` y `para_decidir`); lo que se enseña es `dicho`."""
    from facturas import resumen, version
    from facturas.para_decidir import ver as para_decidir

    meter(b, "una", contraste=BUENA, escaneo=True)  # de un escaneo: la mira una persona
    hoy = version.vale_hasta()  # el último día en que vale: ya avisa
    r = resumen.ver(b, hoy)
    dichos = [c["dicho"] for c in r["pendiente"]]
    assert "1 factura recibida por revisar" in dichos and "facturas recibidas por revisar" in [c["texto"] for c in r["pendiente"]]
    assert any(d.startswith("Esta versión de ") for d in dichos) and not any(d[0].isdigit() and "versión" in d for d in dichos)
    assert any(c["titulo"].startswith("Esta versión de ") for c in para_decidir(b, hoy)["cosas"])
    meter(b, "otra", {**BUENA, "numero_factura": "F-0013"}, contraste=BUENA, escaneo=True)
    assert "2 facturas recibidas por revisar" in [c["dicho"] for c in resumen.ver(b, hoy)["pendiente"]]


def test_lo_que_no_puede_ser_se_dice_y_no_estropea_la_pantalla(b, pedir):  # noqa: F811
    """Con miles de datos mal escritos al azar (22-dic-2026), unos dejaban un «Fallo del programa» (un número de cuatrocientas cifras, un
    identificador que no lo es) y otros se guardaban y luego la pantalla no se podía abrir: medio emoji de un texto cortado justo ahí, que
    no se puede escribir en UTF-8, o la fecha «31/12/9999» de una casilla de fecha con una tecla de más."""
    uno = meter(b, "uno")
    assert pedir("POST", "/api/apartar", {"id": [[]]})[0] == pedir("POST", "/api/emitir/recurrente-quitar", {"id": 10**30})[0] == 400
    enorme = pedir("POST", "/api/comprobar", {"id": uno, "datos": {**BUENA, "total": "9" * 400}})
    assert enorme[0] == 200 and enorme[1]["datos"]["total"] == 0 and enorme[1]["avisos"]  # no es un importe: se queda sin él, y se dice
    assert pedir("POST", "/api/aprobar", {"id": uno, "con_avisos": True, "datos": {**BUENA, "emisor": "Bar \ud83d", "fecha": "9999-12-31"}})[0] == 200
    datos = next(x for x in pedir("GET", "/api/facturas")[1]["facturas"] if x["id"] == uno)["datos"]
    assert datos["emisor"] == "Bar \N{REPLACEMENT CHARACTER}" and datos["fecha"] == ""
    for ruta in ("resumen", "decidir", "trimestre/2026/1", "anual/2026", "conservar", "perfil"):
        assert pedir("GET", "/api/" + ruta)[0] == 200, ruta


def test_medio_emoji_no_llega_a_guardarse():
    from facturas.privado import leer_json

    assert leer_json(b'{"a": ["\\ud83d\\ude00", "x\\udc00", 1, null], "\\ud83d": "\\u00d1"}') == {"a": ["😀", "x\ufffd", 1, None], "\ufffd": "Ñ"}


def test_irse_sin_esperar_la_respuesta_no_es_un_fallo(b, tmp_path, monkeypatch, capsys):  # noqa: F811
    """Cada vez que la persona cambiaba de pantalla antes de que llegara la respuesta quedaba apuntado un «BrokenPipeError» en los fallos
    que se mandan a soporte: con unos clics seguidos, más que los de verdad."""
    import http.client
    import threading

    from facturas import fallos
    from facturas.pantalla import servidor

    monkeypatch.setenv("FACTURAS_MAQUINA", str(tmp_path / "maquina"))
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        for error, apuntados in ((BrokenPipeError(), 0), (ZeroDivisionError(), 1)):
            def falla(self, error=error):
                raise error

            monkeypatch.setattr(s.RequestHandlerClass, "_get", falla)
            c = http.client.HTTPConnection("127.0.0.1", s.server_port)
            c.request("GET", "/api/perfil")
            try:
                assert c.getresponse().status == 500 and apuntados
            except http.client.RemoteDisconnected:
                assert not apuntados
            assert len(fallos.leer()) == apuntados
        try:
            raise ConnectionResetError
        except ConnectionResetError:  # antes de leer la petición: ni se apunta ni sale en la terminal
            s.handle_error(None, ("127.0.0.1", 1))
        assert capsys.readouterr().err == ""
    finally:
        s.shutdown()
        s.server_close()


def test_la_pagina_no_se_toca_hasta_que_llegan_los_datos():
    """Lo que se escribía en «Trimestre», «Año» o la ficha de una factura antes de que llegaran los datos se perdía al pintarlos, y «Enviar
    lo pendiente a la AEAT» fallaba. Lo abre el primer `pedir` de la página; una que no pide nada no puede llevarlo: no se abriría nunca."""
    import re

    from facturas.pantalla import ESTATICOS, WEB

    paginas = {n for n, f in ESTATICOS.values() if f == "text/html"} - {"ayuda.html"}
    for n in paginas:
        html = (WEB / n).read_text()
        guiones = [g for g in re.findall(r'<script src="/([\w-]+\.js)">', html) if g not in ("comun.js", "tamano.js")]
        assert "/comun.js" in html and re.search(r"<main[^>]* inert>", html) and all("pedir(" in (WEB / g).read_text() for g in guiones), n
    assert " inert" not in (WEB / "ayuda.html").read_text() + (WEB / "lanzador.html").read_text() + (WEB / "portal-cliente.html").read_text()


def test_una_casilla_no_se_llama_como_el_recuadro_en_que_esta():
    """`formulario.validez` solo es la casilla si nada más del formulario tiene ese `id`: lo tenía un recuadro, y lo escrito en «El presupuesto vale hasta» no se
    guardaba ni se enseñaba al cambiarlo."""
    from html.parser import HTMLParser

    from facturas.pantalla import WEB

    class Lee(HTMLParser):
        def __init__(self):
            super().__init__()
            self.formularios, self.en = {}, None

        def handle_starttag(self, etiqueta, atributos):
            a = dict(atributos)
            if etiqueta == "form":
                self.en = self.formularios.setdefault(a.get("id"), [])
            elif self.en is not None and etiqueta in ("button", "fieldset", "input", "object", "output", "select", "textarea"):
                self.en.append((a.get("name"), a.get("id")))

        def handle_endtag(self, etiqueta):
            self.en = None if etiqueta == "form" else self.en

    vistas = 0
    for f in sorted(WEB.glob("*.html")):
        (lee := Lee()).feed(f.read_text(encoding="utf-8"))
        for cual, suyos in lee.formularios.items():
            for n, (nombre, _) in enumerate(suyos):
                assert not nombre or nombre not in [i for m, (_, i) in enumerate(suyos) if m != n], f"{f.name}, formulario {cual}: {nombre}"
                vistas += 1
    assert vistas > 50


def test_esc_cierra_el_buscador_aunque_haya_algo_escrito(tmp_path):
    """«Esc para cerrar», pone abajo; en una casilla de buscar el navegador solo borraba lo escrito, y el cuadro se quedaba abierto."""
    import threading

    from facturas.bandeja import Bandeja
    from facturas.pantalla import servidor
    from tests.ventanas import ventanas

    s = servidor(Bandeja(tmp_path / "bar"), 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/resumen');
          v.eval('abrirOrdenes()');
          await v.pon(v.uno('#ordenes input'), 'renta');
          const e = await v.document.suceso(v.uno('#ordenes input'), 'keydown', { key: 'Escape' });
          return [v.$('ordenes').open, e.defaultPrevented];""", url=f"http://127.0.0.1:{s.server_port}")
    finally:
        s.shutdown()
        s.server_close()
    assert r == [False, True]


def test_el_ancho_de_las_casillas_de_una_pagina_no_vale_para_otra():
    """En «Facturas» la base del IVA salía cortada («155,5»): `#lineas` son también las líneas de «Emitir», y los anchos escritos para aquella valían para las dos. Una casilla por su nombre
    (`data-k`) se dice con un identificador que solo está en su página; `#apuntes` es la misma tabla en «Trimestre» y en «Año»."""
    import re

    from facturas.pantalla import WEB

    css = re.sub(r"/\*.*?\*/", "", (WEB / "estilo.css").read_text(encoding="utf-8"), flags=re.S)
    paginas = {f.name: set(re.findall(r'\bid="([\w-]+)"', f.read_text(encoding="utf-8"))) for f in WEB.glob("*.html")}
    reglas = [" ".join(r.split()) for r in re.findall(r"[^{}]*\[data-k[^{}]*(?=\{)", css)]
    for r, cual in [(r, re.search(r"#([\w-]+)", r)) for r in reglas]:  # la que no nombra ninguno es de todas las tablas
        suyas = {n for n, ids in paginas.items() if cual and cual[1] in ids}
        assert not cual or len(suyas) == 1 or suyas == {"anual.html", "trimestre.html"} and cual[1] == "apuntes", (r, suyas)
    assert len(reglas) > 20


def test_los_guiones_de_cada_pagina_se_entienden_juntos(tmp_path):
    """`comun.js` y el de la página comparten nombres: con uno repetido (`let` o `const` en los dos), el segundo no llega a ejecutarse y la página se queda en blanco."""
    import re
    import shutil
    import subprocess

    from facturas import privado

    if not shutil.which("node"):
        pytest.skip("hace falta node")
    web = Path(privado.__file__).parent / "web"
    paginas = {f.name: re.findall(r'<script src="/([\w-]+\.js)"', f.read_text()) for f in sorted(web.glob("*.html"))}
    assert paginas["index.html"] == ["tamano.js", "comun.js", "pantalla.js"] and len(paginas) > 15
    for pagina, guiones in paginas.items():
        if not guiones or not all((web / g).exists() for g in guiones):  # «portal.js» del portal del cliente es otro fichero (`portal_servidor`)
            continue
        f = tmp_path / "juntos.js"
        f.write_text("\n".join((web / g).read_text() for g in guiones))
        r = subprocess.run(["node", "--check", str(f)], capture_output=True, text=True)
        assert r.returncode == 0, f"{pagina}: {r.stderr[:600]}"


# --- El nombre y el NIF del negocio ---

def test_el_nombre_y_el_nif_se_cambian_en_inicio(b, tmp_path, monkeypatch):  # noqa: F811
    """Un nombre mal escrito al empezar salía en todas las facturas emitidas, y solo se podía cambiar con una orden de terminal."""
    import http.client
    import threading

    from facturas.emitir import Emision
    from facturas.lanzador import recientes, recordar
    from facturas.pantalla import servidor

    monkeypatch.setenv("FACTURAS_MAQUINA", str(tmp_path / "maquina"))
    apuntado = []
    s = servidor(b, 0, apuntar=lambda que, detalle: apuntado.append((que, detalle)))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    recordar(b.carpeta.resolve(), "El de antes")

    def pide(ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=20)
        c.request("POST" if cuerpo else "GET", ruta, json.dumps(cuerpo) if cuerpo else None, {"X-Facturas": "1"})
        r = c.getresponse()
        return r.status, json.loads(r.read())

    b.negocio = {**b.negocio, "otra cosa": "sigue"}
    try:
        assert pide("/api/negocio") == (200, {"nombre": b.negocio["nombre"], "nif": b.negocio["nif"], "emitido": False})
        for malo, dice in (({"nombre": "  ", "nif": "00000001R"}, "nombre"), ({"nombre": "Bar", "nif": "00000001A"}, "NIF"), ({"nombre": "Bar", "nif": ""}, "NIF")):
            codigo, r = pide("/api/negocio", malo)
            assert codigo == 409 and dice in r["error"]
        # el NIF de un proveedor suyo pasa a ser el del negocio: sus facturas por revisar se miran otra vez
        codigo, r = pide("/api/negocio", {"nombre": "  Bar   Bueno\t ", "nif": " es-00000003-A "})
        assert codigo == 200 and r == {"nombre": "Bar Bueno", "nif": "00000003A", "emitido": False} and b.negocio["otra cosa"] == "sigue"
        assert recientes()[0]["nombre"] == "Bar Bueno" and apuntado == [("negocio", {"cambia": ["nombre", "nif"]})]
        e = Emision(b)
        e.ajustes = {"direccion": "Calle Inventada, 1"}
        f = e.emitir({"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": 10, "tipo": 10}]}, date(2026, 12, 17))
        with b._db() as db:
            assert "Bar Bueno" in db.execute("SELECT xml FROM registros").fetchone()[0] and f["total"] == 11
        codigo, r = pide("/api/negocio", {"nombre": "Bar Bueno", "nif": "00000001R"})
        assert codigo == 409 and "otro negocio" in r["error"] and b.negocio["nif"] == "00000003A"
        copia = e.pdf(f["numserie"])
        assert pide("/api/negocio", {"nombre": "Bar Mejor", "nif": "00000003A"}) == (200, {"nombre": "Bar Mejor", "nif": "00000003A", "emitido": True})
        assert e.comprobar_cadena() == [] and apuntado[-1] == ("negocio", {"cambia": ["nombre"]}) and e.pdf(f["numserie"]) == copia
    finally:
        s.shutdown(), s.server_close()
