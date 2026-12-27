"""A dónde lleva cada aviso (`donde`): todos abrían el trimestre por la parte que se miró la última vez, que casi nunca era la que tocaba."""
import re
from datetime import date
from pathlib import Path

from facturas import cuentas, donde, niveles
from facturas.bandeja import Bandeja
from facturas.para_decidir import ver as para_decidir
from test_limites import apunta
from test_pantalla import BUENA, b, meter, pedir  # noqa: F401 (moldes)

WEB = Path(donde.__file__).parent / "web"


def lleva(texto, t=4, p=None):
    x = donde.de(texto, 2026, t, p)
    return x and x["enlace"].replace("/trimestre#2026/", "").replace("/anual#2026/", "año/")


def test_cada_aviso_a_su_sitio():
    for texto, sitio in (
        ("Falta decir qué tipo de gasto es: Bebidas Sur", "4/tratos"),
        ("No hay ningún ingreso apuntado en este trimestre.", "4/ingresos"),
        ("Falta el epígrafe del IAE: sin él, Hacienda no acepta los libros.", "4/datos-epigrafe"),
        ("Al epígrafe 972 le falta la última cifra: 972.1 (Servicios de peluquería señoras y caballeros). Escríbelo entero en «Datos del año».", "4/datos-epigrafe"),
        ("El epígrafe 999.9 no está en la tabla de Hacienda: míralo en el alta. Si es profesional, elígelo en «Datos del año», «Tipo de actividad».", "4/datos-epigrafe"),
        ("El epígrafe 722 es de varias actividades (empresarial: transporte; profesional: gestores): elige cuál en «Datos del año», «Tipo de actividad».", "4/datos-actividad"),
        ("No se ha escrito el beneficio del año anterior. Si fue de 12.000 € o menos, el 130 baja entre 25 y 100 € (casilla 13).", "4/datos-beneficio_anterior"),
        ("En «Datos del año» pone que el negocio empezó el 05/10/2026, y hay ventas del 2T de 2026: corrige lo que esté mal. Mientras, se cuenta desde ese trimestre.", "4/datos-inicio"),
        ("En «Datos del año» pone que el negocio cerró el 15/06/2027, y hay ventas de después: si sigue abierto, quita ese día.", "4/datos-cese"),
        ("Hay sueldos y ninguna retención escrita. Si las nóminas llevan IRPF, escríbelo en la columna «Retención»: va al 111.", "4/gastos"),
        ("Una factura ha entrado después: luz.pdf. Dilo en «Facturas que llegaron tarde».", "4/tardias"),
        ("Falta decir quiénes forman la comunidad y qué parte tiene cada uno (en «Datos del año», «Quiénes la forman»).", "4/participes"),
        ("Módulos: falta la población del municipio, que decide el índice corrector especial (taxi).", "4/modulos"),
        ("Criterio de caja: Comunidad Sol 2026-020 sin fecha de cobro: escribe cuándo en «Cobros y pagos» o en la columna «Cobro» de «Ingresos».", "4/caja"),
        ("En el banco hay cargos de este trimestre sin explicar (1, 5,00 €): puede faltar alguna factura.", "/banco"),
        ("«Seguros» está escrito a mano (75,00 €) y también viene del banco (412,36 €): cuentan los dos, que no son del mismo importe.", "4/gastos"),
        ("En «Banco», un pago a Hacienda cuenta como gasto del negocio (80,00 €). Una tasa o un tributo del local sí lo son; el IVA, no.", "/banco"),
        ("Hay un registro de facturas emitidas sin enviar a la AEAT: con VERI*FACTU se envían en cuanto se emiten.", "/emitir"),
        ("Bienes de inversión sin dar de alta, que aún no se amortizan (1): Hornos Inventados SL. Añádelos en «Año».", "año/bienes"),
        ("349: Falta la persona de contacto (en «Año», en «Quién declara»).", "año/quien"),
        ("Para el 180 del año hacen falta la referencia catastral y la dirección del local: se escriben en «Año», en la ficha de quien lo alquila.", "año/m190"),
        ("Facturas que cobran el IVA de la aduana o aranceles, y falta el DUA: Transportes Inventados SL 77.", "/#anadir"),
        ("El 303 del 1T ya se presentó y ahora sale distinto: 1,00 € presentado, 2,00 € ahora. Algo se ha tocado después. Si lo de ahora es lo bueno, se corrige con una "
         "autoliquidación rectificativa: en el 1T, en «Corregir lo presentado».", "1/corregir"),
        ("El 347 de 2026 ya se presentó y ahora no sale igual: cambia una línea. Algo se ha tocado después. Si lo de ahora es lo bueno, hay que cambiarlo también en Hacienda: en «Año» "
         "(2026), en «Corregir lo presentado».", "año/corregir"),
        ("La casilla 02 del 130 lleva 120,00 € de gastos de difícil justificación.", None),  # es solo para saberlo
        # a la casilla del día, que si no hay que buscarla entre todas las de «Datos del año»
        ("En «Datos del año» pone que el negocio empezó el 01/04/2026: el 1T de 2026 es de antes, y no hay nada que presentar.", "4/datos-inicio"),
        ("La rebaja de los pagos a cuenta de antes (casilla 15 del 130) no se resta en este: de enero a marzo no hay nada apuntado. Escribe en «Datos del año» qué día empezó el negocio: si "
         "fue este año, está bien así.", "4/datos-inicio"),
        ("En «Datos del año» pone que el negocio cerró el 30/09/2026, y hay ventas de después: si sigue abierto, quita ese día.", "4/datos-cese"),
        ("La cifra de negocios de 2025 (90.000,00 €), que decide el tipo del Impuesto sobre Sociedades, sale de los ingresos apuntados aquí ese año. Si fue otra, escríbela en «Datos del año».",
         "4/datos-incn_anterior"),
        ("No se ha escrito qué parte tiene cada uno: se reparte a partes iguales, que es lo que vale si no consta otra cosa (art. 89.3 de la Ley del IRPF).", "4/participes"),
        ("Parece que la caja está apuntada por semanas o por meses. Apunta una línea por día, con el total de ese día.", "4/ingresos"),
        ("En el banco hay entradas de dinero de este trimestre sin decir qué son (1, 5,00 €): míralas en «Banco».", "/banco#cobro"),
        ("Has pagado 80,00 € por clientes hace más de tres meses y no está en ninguna factura (Bar Sol): márcalo al emitir la siguiente.", "/emitir#fondos"),
        ("Sociedad: no hay 130. Los pagos fraccionados (202) y el Impuesto sobre Sociedades del año (200) salen en «Contabilidad».", "/contabilidad#2026/impuesto"),
        ("Modelo 349: hay operaciones con empresas de otros países de la UE; el 349 de este trimestre sale abajo (4.000,00 €).", "4/349"),
    ):
        assert lleva(texto) == sitio, texto
    # quien va en módulos dice allí el día en que cerró: la casilla de «Datos del año» no le sale
    cerro = "En «Datos del año» pone que el negocio cerró el 30/09/2026: el 4T de 2026 es de después, y no hay nada que presentar."
    assert lleva(cerro, p={"datos": {"modulos": True}}) == "4/modulos" and lleva(cerro, p={"datos": {"modulos": None}}) == "4/datos-cese"
    # un aviso del año que se arregla en un trimestre: el de la línea de la que habla
    linea = {"t": 2, "nif": "", "nombre": "Boda", "base": 4000, "cuota": 400}
    assert lleva("Hay ingresos de más de 3.005,06 € sin NIF del cliente: si es una sola persona o empresa, hace falta su NIF para el 347.", 0, {"ingresos": [linea]}) == "2/ingresos"
    assert lleva("Hay ingresos sin IVA: se han puesto como exentos (casilla 105).", 0, {"ingresos": [linea | {"t": 1}, linea | {"t": 3, "cuota": 0}]}) == "3/ingresos"
    for texto in ("Hay 2 trimestres sin marcar como presentados.", "390: hay trimestres sin marcar como presentados; el resumen del año se presenta cuando los cuatro 303 lo están."):
        assert donde.de(texto, 2026, 0, {"hecho": {1: {}, 2: {}}}) == {"enlace": "/trimestre#2026/3", "texto": "Ir a marcarlos"}
    # lo mal escrito, en la lista donde está
    mal = {"errores": [{"t": 2, "lista": "otros", "grave": True}, {"t": 0, "lista": "modulos", "grave": False}]}
    assert lleva("Hay líneas del 2T con algo mal escrito y no están en las cuentas.", 4, mal) == "2/gastos"
    assert lleva("Hay algo mal escrito en «Tipo de gasto de cada proveedor» o en «Datos del año» (está señalado en su casilla).", 4, mal) == "4/modulos"


def test_los_avisos_corrientes_llevan_a_un_sitio_que_existe():
    """El de cada aviso de `niveles.AVISOS`: la parte la entiende la página, y la casilla de «Datos del año» está en ella."""
    js, html, anual = ((WEB / f).read_text() for f in ("trimestre.js", "trimestre.html", "anual.html"))
    partes = {*re.findall(r"\['(\w+)', '[^']+'\]", js[js.index("const PARTES = "):js.index("function verParte")]), *re.findall(r"(\w+): '", re.search(r"const DE_LA_PARTE = \{(.*?)\}", js)[1])}
    assert partes == {"ingresos", "gastos", "tratos", "datos", "caja", "tardias", "participes", "modulos"}
    datos, llevan = html[html.index('<fieldset id="datos">'):html.index('id="seccion_participes"')], 0
    for _, _, ejemplo in niveles.AVISOS:
        if not (x := donde.de(ejemplo, 2026, 4)):
            continue
        llevan += 1
        if m := re.fullmatch(r"/trimestre#2026/[1-4](?:/(\w+)(?:-(\w+))?)?", x["enlace"]):
            assert (m[1] is None or m[1] in partes | {"349", "369"} or f'data-cual="{m[1]}"' in html) and (m[2] is None or f'name="{m[2]}"' in datos), x["enlace"]
        elif m := re.fullmatch(r"/anual#2026/(\w+)", x["enlace"]):
            assert f'data-cual="{m[1]}"' in anual, x["enlace"]
        elif x["enlace"].startswith("/ayuda#"):
            assert f'id="{x["enlace"].split("#")[1]}"' in (WEB / "ayuda.html").read_text(), x["enlace"]
        else:
            assert x["enlace"].split("#")[0] in niveles.MENU, x["enlace"]
    assert llevan > 100


def test_el_enlace_dice_el_nombre_que_se_ve_alli():
    """En «Sencillo», un aviso acababa en «Ir a «Modelos 190 y 180»», y en ese nivel el apartado se llama «Lo retenido (190 y 180)»."""
    comun, anual, trimestre, html, suyo = ((WEB / f).read_text() for f in ("comun.js", "anual.js", "trimestre.js", "anual.html", "trimestre.html"))
    llanas = dict(re.findall(r"'([^']+)': '([^']+)'", re.search(r"const PARTES_LLANAS = \{(.*?)\};", comun, re.S)[1]))
    llanas |= {donde.SITIOS[k][1]: llano for k in ("banco", "emitir", "almacen", "sii", "contabilidad", "facturas") if (llano := niveles.MENU[donde.SITIOS[k][0].split("#")[0]][1])}
    indice = {cual: (texto, llano or texto) for cual, texto, llano in re.findall(r"\['(\w+)', '([^']+)'(?:, '([^']+)')?\]", re.search(r"const APARTADOS = \[(.*?)\];", anual, re.S)[1])}
    de_antes, en_llano = (dict(re.findall(r"\['(\w+)', '([^']+)'\]", x)) for x in (re.search(r"const PARTES = \[(.*?)\];", trimestre)[1], re.search(r"PARTES\.splice\((.*?)\);", trimestre)[1]))
    for k, (direccion, nombre) in donde.SITIOS.items():
        llano = llanas.get(nombre, nombre)
        if direccion.startswith("/anual"):
            titulo = re.search(rf'<h2 data-cual="{k}"[^>]*>([^<]+)', html)[1]
            assert titulo.startswith(nombre) and llano == indice[k][1], k
        elif k in de_antes:
            assert (nombre, llano) == (de_antes[k], en_llano[k]), k
        elif direccion.startswith("/trimestre"):  # un apartado de una de las partes: se llama igual en todos los niveles
            assert re.search(rf'id="seccion_{k}"[^>]*>\s*<h2>{nombre}', suyo) and llano == nombre, k
    assert llanas["Modelos 190 y 180"] == "Lo retenido (190 y 180)" and llanas["Facturas"] == "Gastos y facturas"


def test_el_enlace_abre_su_parte(tmp_path):
    """La página del trimestre se abría por la parte que se miró la última vez, dijera lo que dijera el enlace."""
    from test_repaso_pantallas import _node

    caso = r"""
    process.on('unhandledRejection', () => {});
    const abiertas = [], casillas = [], pedidos = [];
    ids.datos = cosa({ querySelector: s => { if (s.startsWith('[name')) casillas.push(s); return cosa(); } });
    const ctx = pagina(GUION, { sessionStorage: { getItem: () => 'gastos', setItem: (_, v) => abiertas.push(v) }, boton: () => cosa(), setInterval() {}, addEventListener() {}, window: cosa(), navigator: cosa(),
      irACasilla: c => pedidos.push(c) });
    await espera(30);
    abiertas.length = casillas.length = 0;
    vm.runInContext('d = { año: 2026, t: 4 }', ctx);
    for (const x of ['tratos', 'datos-pendiente', 'tardias', 'modulos', '303-71', '349']) await vm.runInContext(`irA([null, '2026', '4', '${x}'])`, ctx);
    console.log(JSON.stringify({ abiertas, dato: casillas.includes('[name="pendiente"]'), pedidos }));
    """
    assert _node(tmp_path, "trimestre.js", caso) == {"abiertas": ["tratos", "datos", "gastos", "datos"], "dato": True, "pedidos": ["303-71", "349"]}


def test_los_de_una_sociedad_llevan_a_su_casilla():
    """«Falta la cifra de negocios del año anterior: sin ella se aplica el 25 %» no decía dónde se escribe, ni llevaba allí."""
    from facturas.sociedades import falta_base_202, modelo_200

    html = (WEB / "trimestre.html").read_text()
    cifra = next(x for x in modelo_200(2026, {}, 10000, 0, 0, 0)["avisos"] if "cifra de negocios" in x)
    for texto, campo in ((cifra, "incn_anterior"), ("Falta el capital social en «Datos del año»: el asiento de apertura lo deja todo en resultados de años anteriores.", "capital"),
                         (falta_base_202(2026, ["1P", "2P", "3P"]), "base_202_1p"), (falta_base_202(2026, ["2P", "3P"]), "base_202")):
        assert lleva(texto) == f"4/datos-{campo}" and f'name="{campo}"' in html, texto


def test_la_factura_que_nombra(b):  # noqa: F811
    def aprobada(nombre, **k):
        i = meter(b, nombre, d := BUENA | k)
        b.decidir(i, "aprobada", d)
        return i
    uno = aprobada("tique ferreteria", emisor="Ferretería Inventada", numero_factura="T-1", fecha="2026-02-03")
    dos = aprobada("tique ferreteria 2", emisor="Ferretería Inventada", numero_factura="T-2", fecha="2026-02-05")
    p = {"facturas": b.todas()}
    # por su fichero (y no el que se llama parecido), por quien la da y su número y, de una repetida, la segunda
    assert lleva("Facturas aprobadas sin desglose de IVA, de las que no se deduce nada (1): tique ferreteria 2.pdf", 1, p) == f"/#{dos}"
    assert donde.de("Facturas aprobadas sin desglose de IVA, de las que no se deduce nada (1): tique ferreteria.pdf", 2026, 1, p) == {"enlace": f"/#{uno}", "texto": "Ver la factura"}
    assert lleva("El IVA no sale: Ferretería Inventada T-2, base 10,00 € al 21 % y cuota 3,00 €.", 1, p) == f"/#{dos}"
    assert lleva("¿Repetida? Ferretería Inventada: T-1 (03/02/2026) y T-2 (05/02/2026), las dos de 1.100,00 €.", 1, p) == f"/#{dos}"
    # si solo dice de quién es, la de ese trimestre; y lo que no es de ninguna, a donde estaría escrito
    assert lleva("Hay facturas con recargo de equivalencia: Ferretería Inventada. Su IVA no se ha deducido.", 1, p) == f"/#{uno}"
    assert lleva("Hay facturas con recargo de equivalencia: Ferretería Inventada. Su IVA no se ha deducido.", 3, p) is None
    assert lleva("El IVA no sale: Bodas de Cuento 12, base 10,00 € al 21 % y cuota 3,00 €.", 1, p) == "1/ingresos"
    # un suplido dice antes de quién es, y el nombre tiene que estar entero: «Sol» no es la de «Solo…»
    sol = aprobada("sol", emisor="Sol", numero_factura="S-9", fecha="2026-02-09")
    p = {"facturas": b.todas()}
    assert lleva("El suplido de 18,45 € a Ferretería Inventada (03/02/2026) está también entre tus gastos, con la factura T-2. Aparta la factura o quita el suplido.", 1, p) == f"/#{dos}"
    assert lleva("El suplido de 18,45 € a Tasas de Fábula (03/02/2026) está también entre tus gastos, con la factura T-2. Aparta la factura o quita el suplido.", 1, p) == "/emitir#fondos"
    assert lleva("Facturas sin IVA de Sol. Solo se deducen a medias.", 1, p) == f"/#{sol}" and lleva("Facturas sin IVA. Solo se deducen a medias.", 1, p) is None


def test_en_cada_pantalla(b, pedir):  # noqa: F811
    d = BUENA | {"emisor": "Ferretería Inventada", "numero_factura": "T-1", "fecha": "2026-02-03", "iva": [], "total": 18.45}
    b.decidir(i := meter(b, "tique", d), "aprobada", d)
    suyos = {c["titulo"].split(" ", 3)[2]: (c["enlace"], c["enlace_texto"]) for c in para_decidir(b, date(2026, 4, 10))["cosas"] if c["tipo"] == "aviso"}
    assert suyos["qué"] == ("/trimestre#2026/1/tratos", "Ir a «Tipo de gasto»") and suyos["sin"] == (f"/#{i}", "Ver la factura")
    assert suyos["epígrafe"] == ("/trimestre#2026/1/datos-epigrafe", "Ir a «Datos del año»")
    avisos = pedir("GET", "/api/trimestre/2026/1")[1]["avisos"]
    assert {"enlace": f"/#{i}", "texto": "Ver la factura"} in [a["donde"] for a in avisos] and all("donde" in a for a in avisos)
    a = pedir("GET", "/api/anual/2026")[1]
    assert len(a["graves_donde"]) == len(a["graves"]) and {"enlace": "/trimestre#2026/1", "texto": "Ir a marcarlos"} in a["graves_donde"]


def test_lo_que_se_busca_con_ctrl_k(tmp_path, pedir, monkeypatch):  # noqa: F811
    """El buscador contestaba «Nada con eso» a renta, 347, 390, 190, bienes y retenciones. Solo sale lo que ese negocio tiene."""
    from medicion.casos import _modulo

    def sitios(perfil):
        _modulo(perfil).crear(tmp_path / perfil)
        return {x["texto"].split(",")[0].replace(" del 4T de 2026", "").replace(" de 2026", ""): x["enlace"] for x in donde.sitios(Bandeja(tmp_path / perfil))}
    monkeypatch.setattr(cuentas, "por_defecto", lambda hoy=None, b=None: (2026, 4))
    monkeypatch.setattr(cuentas, "año_por_defecto", lambda b, hoy=None: 2026)
    bar, sl, recargo = sitios("bar"), sitios("sociedad"), sitios("recargo")
    assert bar["Modelo 303"] == "/trimestre#2026/4/303-71" and bar["Modelo 111"] == "/trimestre#2026/4/111-30" and bar["Modelo 390"] == "/anual#2026/86"
    assert bar["Modelo 347"] == "/anual#2026/m347" and bar["Renta (modelo 100)"] == "/anual#2026/renta" and bar["Bienes de inversión"] == "/anual#2026/bienes"
    assert "Modelo 130" in bar and "Modelo 131" not in bar and "Modelo 184" not in bar and "Módulos" not in bar
    assert "Modelo 130" not in sl and "Renta (modelo 100)" not in sl and sl["Impuesto sobre Sociedades (200 y 202)"] == "/contabilidad#2026/impuesto"
    # la contabilidad no salía ni por «430», ni por «balance», ni por «diario»
    assert bar["Balance"] == "/contabilidad#2026/balance" and bar["Libro diario"] == "/contabilidad#2026/diario" and "Depósito de las cuentas" not in bar
    assert sl["430 Clientes"] == "/contabilidad#2026/mayor-430" and sl["Depósito de las cuentas"] == "/contabilidad#2026/deposito" and sl["Cerrar 2026: qué falta"] == "/contabilidad#2026/cierre"
    assert "Balance" not in recargo and recargo["Cerrar 2026: qué falta"] == "/contabilidad#2026/cierre"  # va por libros registro, y el año se cierra igual
    assert "Modelo 303" not in recargo and "Modelo 390" not in recargo and "Modelo 130" in recargo
    # en una comunidad de bienes hay un 130 por persona: el primero lleva solo su número, y con «130.0» el enlace abría el trimestre de ahora por el principio
    assert sitios("comunidad")["Modelo 130"] == "/trimestre#2026/4/130-19"
    en = {"/trimestre": "trimestre.js", "/anual": "anual.js", "/contabilidad": "contabilidad.js"}  # y la página de cada uno lo entiende
    entiende = {r: re.compile(re.search(r"const DIRECCION = /(.*?)/;", (WEB / f).read_text())[1].replace("\\/", "/")) for r, f in en.items()}
    for perfil in ("bar", "sociedad", "recargo", "comunidad"):
        for x in donde.sitios(Bandeja(tmp_path / perfil)):
            ruta, _, detras = x["enlace"].partition("#")
            assert entiende[ruta].match("#" + detras), x
            assert bool(x["llano"]) != ("/mayor-" in x["enlace"])  # las cuentas del plan contable no salen en los niveles llanos
    codigo, r = pedir("GET", "/api/sitios")
    assert codigo == 200 and all(x["llano"] and x["enlace"].startswith("/") for x in r["sitios"])


def test_el_buscador_no_ofrece_modelos_de_antes_de_empezar(tmp_path, monkeypatch):
    """Quien empieza en enero de 2027: el trimestre que toca es ese, y del 4.º de 2026 no hay nada que enseñar."""
    b = Bandeja(tmp_path)  # noqa: F811
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"datos": h["datos"] | {"inicio": "2027-01-08", "epigrafe": "673.2"}, "version": 1})
    de_verdad = cuentas.por_defecto
    monkeypatch.setattr(cuentas, "por_defecto", lambda hoy=None, b=None: de_verdad(date(2027, 1, 12), b))
    monkeypatch.setattr(cuentas, "año_por_defecto", lambda b, hoy=None: 2027)
    modelos = [x["enlace"] for x in donde.sitios(b) if x["texto"].startswith("Modelo 303") or x["texto"].startswith("Modelo 130")]
    assert modelos == ["/trimestre#2027/1/303-71", "/trimestre#2027/1/130-19"]
    monkeypatch.setattr(cuentas, "por_defecto", lambda hoy=None, b=None: (2026, 4))  # y si se está mirando uno de antes, sus modelos no salen
    assert not [x for x in donde.sitios(b) if x["enlace"].startswith("/trimestre#2026/4/303")]


def test_un_aviso_para_saber_no_llena_el_menu_de_paso_a_paso(tmp_path, monkeypatch):
    """En «paso a paso», una pantalla sale en el menú si algo espera en ella: que un aviso informativo lleve a «Contabilidad» no la trae."""
    b = Bandeja(tmp_path)  # noqa: F811
    apunta(b, 2026, "ingresos", 11, base="100", tipo="21")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"metodo_irpf": "normal", "epigrafe": "673.2"}})
    monkeypatch.setattr("facturas.para_decidir.ver", lambda b, hoy=None: para_decidir(b, date(2026, 12, 21)))
    cosas = para_decidir(b, date(2026, 12, 21))["cosas"]
    assert any(c["enlace"].startswith("/contabilidad") and c["gravedad"] == "ojo" for c in cosas)
    assert "/contabilidad" not in niveles.con_algo(b) and "/anual" in niveles.con_algo(b)  # lo del nombre para Hacienda sí espera a la persona
