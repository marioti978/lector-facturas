"""A dónde lleva cada aviso: la parte del trimestre o del año, la pantalla o la factura donde se arregla lo que dice.

Un aviso es una frase (`cuentas.preparar`, `cuentas.anual`), y todos llevaban al trimestre, que se abre por la parte que se miró la última vez: «Falta decir
qué tipo de gasto es» enseñaba los ingresos. Casi todos nombran el sitio entre comillas («Tipo de gasto», «Datos del año», «Banco»…) y de ahí sale el enlace
(`NOMBRES`); los que no lo nombran, o nombran antes otra cosa, van en `SABIDOS`; la factura, por su fichero o por quién la da y su número. Lo que es solo para
saberlo no lleva a ningún sitio. Una prueba mira que los avisos corrientes (`niveles.AVISOS`) lleven donde deben.

También lo que se encuentra al buscar con Ctrl + K (`sitios`): los modelos de este negocio y los apartados de «Trimestre», «Año» y «Contabilidad»."""

import re

from . import rectificar, sustitutivas
from .bandeja import quieta
from .comprobar import fecha_escrita
from .importes import solo_codigo
from .inicio import por_marcar

TRIMESTRE, AÑO = "/trimestre#{año}/{t}/", "/anual#{año}/"
# Cada sitio: su dirección y cómo se llama. Lo de detrás de la última barra lo entienden `irA` (trimestre.js) y `verApartado` (anual.js)
SITIOS = {
    **{k: (TRIMESTRE + k, v) for k, v in (("ingresos", "Ingresos"), ("gastos", "Gastos sin factura"), ("tratos", "Tipo de gasto"), ("datos", "Datos del año"),
                                          ("caja", "Cobros y pagos"), ("tardias", "Facturas que llegaron tarde"), ("participes", "Quiénes la forman"), ("modulos", "Módulos"))},
    **{k: (AÑO + k, v) for k, v in (("bienes", "Bienes de inversión"), ("quien", "Quién declara"), ("m347", "Modelo 347"), ("m190", "Modelos 190 y 180"), ("renta", "Renta"))},
    "entradas": ("/banco#cobro", "Banco"), "banco": ("/banco", "Banco"), "fondos": ("/emitir#fondos", "Emitir"), "emitir": ("/emitir", "Emitir"),
    "almacen": ("/almacen", "Almacén"), "sii": ("/sii", "SII"),
    "impuesto": ("/contabilidad#{año}/impuesto", "Contabilidad"), "contabilidad": ("/contabilidad#{año}", "Contabilidad"), "facturas": ("/", "Facturas"),
}
# Lo que un aviso puede nombrar entre comillas, y qué sitio es. «Año» a secas es uno de sus apartados: lo dice `SABIDOS`
NOMBRES = {v: k for k, (_, v) in SITIOS.items()} | {
    "Tipo de gasto de cada proveedor": "tratos", "Gasto %": "tratos", "IVA %": "tratos", "Solo esta parte": "tratos", "Media del año": "modulos", "Forma": "datos",
    "Régimen de IVA": "datos", "Tipo de actividad": "datos", "Pago a cuenta de la renta (130)": "datos", "Ya amortizado": "bienes"}
DENTRO = {"datos": ("participes", "modulos")}  # nombrado un sitio y, detrás, uno de los suyos, vale el de dentro
# Los que se dicen de otra manera. «factura»: la que nombra; «anadir»: hay que traer un papel que falta; «»: vale lo que nombran entre comillas
SABIDOS = tuple((re.compile(patron, re.S), sitio) for patron, sitio in (
    (r".*«Facturas que llegaron tarde»|Facturas de \d{4} que llegaron .* no se deduce aquí", "tardias"),
    (r"Mercancía o bienes comprados fuera de la UE, y falta|Facturas que cobran el IVA de la aduana .* falta el DUA|«.*» llega cada mes|En \d{4} llegaba cada mes", "anadir"),
    (r"Recibos de un banco o una financiera|Falta decir qué tipo de gasto|Compras en otro país de la UE tomadas como servicios", "tratos"),
    (r"¿Repetida\?|El IVA no sale|En la factura |Facturas |Compras de mercancía sin recargo|Hay facturas con recargo|Un proveedor ha recuperado|DUA |El 1\d5 de este trimestre "
     r"lleva|Recibos de agricultores|Retención hecha solo sobre el precio|Gastos de un trimestre ya presentado|El suplido de ", "factura"),
    (r"No hay ningún ingreso|El ingreso .* está apuntado|Al banco han entrado|Hay ingresos (?:de más de|sin IVA: )|Parece que la caja está apuntada"
     r"|369: hay ventas por la ventanilla única escritas a mano", "ingresos"),
    (r"Hay sueldos |Para el 190 falta el NIF|En el banco hay nóminas|«.*» está escrito a mano (?:\(.*?\) )?y también viene del banco|Hay amortizaciones escritas a mano", "gastos"),
    (r"En el banco hay cargos", "banco"), (r"En el banco hay entradas", "entradas"),
    (r"Hay (?:un|\d+) registros? de facturas emitidas|El registro de la ", "emitir"),
    (r"(?:Un movimiento|\d+ movimientos) del banco (?:es una provisión|son provisiones)|Has pagado .* por clientes|Al libro de provisiones", "fondos"),
    (r"Sociedad: no hay 130", "impuesto"),
    (r"Factura de venta que no está|Hay bienes de inversión comprados en", ""),
    (r"Bien(?:es)? |El bien de la factura|El negocio cerró el \S+ y no se ha dicho|Venta (?:sin IVA )?de un (?:bien|inmueble)|Al libro de bienes|Hay bienes de inversión con algo|Este año los bienes", "bienes"),
    (r"Para el 180 del año|Fuera del 347 por llevar retención", "m190"),
    (r"Alquileres sin retención en el 347", "m347"),
    (r"Prorrata \w+: en el apartado 12 del 390", "quien"),
    (r"Modelo 184: la parte de |No se ha escrito qué parte tiene cada uno", "participes"),
    (r"SII: (?!empieza)", "sii"),
    (r"Almacén: ", "almacen"),
    (r"Criterio de caja(?:: (?!el volumen)|, cobros)", "caja"),
    (r"Módulos(?: de temporada)?: (?!en \d{4}|a este paso|la actividad empezó|en el 4|cese|«)|Módulos sin ningún dato-base: el ingreso a cuenta", "modulos"),
))
# Los de «Datos del año» que no lo nombran, y cuál de todas sus casillas es la de cada uno
DE_LOS_DATOS = re.compile(r"(?:Falta el|El) epígrafe |No se ha escrito el beneficio|El beneficio de |130: has dicho|IVA en declaración anual: la (?:cuota de referencia|primera venta)")
CASILLAS = tuple((re.compile(patron, re.S), campo) for patron, campo in (
    (r"\d{4} empieza con los datos", ""), (r"Falta el epígrafe|Al epígrafe |El epígrafe \S+ no está", "epigrafe"), (r"El epígrafe ", "actividad"),
    (r"No se ha escrito el beneficio|El beneficio de |Como el negocio empezó", "beneficio_anterior"), (r".*el negocio cerró el ", "cese"),
    (r".*(?:el negocio empezó|qué día empezó el negocio)|Compras de antes de empezar|IVA en declaración anual: la primera venta", "inicio"),
    (r"La cifra de negocios de .*Impuesto sobre Sociedades", "incn_anterior"), (r"En «Datos del año» de \d{4} el negocio es", "forma"),
    (r".*Elige «Estimación directa normal»", "metodo_irpf"), (r".*IVA a compensar", "pendiente"), (r".*cuota de referencia", "cuota_referencia"),
    (r"130.*cifra de negocios(?!.*No se presenta)", "cifra_negocios"), (r".*«Pago a cuenta de la renta|130: ", "pagos_130"), (r".*porcentaje provisional", "prorrata_provisional"),
    (r".*prorrata definitiva", "prorratas_anteriores"), (r"IVA en declaración anual: .*criterio de caja", "criterio_caja"),
    (r".*[Rr]égimen de IVA|En el IVA, una actividad|IVA en declaración anual", "regimen_iva"), (r"SII", "sii"), (r".*[Pp]rorrata", "prorrata"), (r".*«Forma»", "forma"),
    (r"El último 303 del año|.*(?:falta la cuenta|la cuenta de la devolución)", "devolucion"),
    (r"Falta el capital social", "capital"), (r"Falta la cifra de negocios del año anterior", "incn_anterior"),
    (r"No se sabe la base de los pagos fraccionados.*del 202 de abril", "base_202_1p"), (r"No se sabe la base de los pagos fraccionados", "base_202"),
))


def _nombra(texto, x):
    """Dónde nombra ese texto a `x`, entero: «Sol» no está en «Solo se deduce…». -1 si no lo nombra."""
    return m.start() if x in texto and (m := re.search(rf"(?<!\w){re.escape(x)}(?!\w)", texto)) else -1


def _factura(texto, año, t, facturas):
    """El id de la factura que nombra ese aviso: por su fichero o por quién la da y su número. Si solo dice de quién es, la primera de ese proveedor en ese
    trimestre; de una repetida, la segunda, que suele ser la que sobra."""
    sale, suyas = [], []
    for f in facturas:
        d = f["datos"]
        emisor, numero, dia = (d.get("emisor") or "").strip(), (d.get("numero_factura") or "").strip(), d.get("fecha") or ""
        dichos = [f["fichero"], *((f"{emisor} {numero}", f"{emisor}: {numero}", f"{numero} de {emisor}", f"{numero} ({fecha_escrita(dia)})") if emisor and numero else ()),
                  *([numero] if len(solo_codigo(numero)) >= 14 else [])]  # el de un documento de la aduana no es de nadie más
        suya = emisor and _nombra(texto, emisor) >= 0
        if suya and numero:
            dichos.append(f"la factura {numero}")  # la de un suplido, que dice antes de quién es
        if hay := [i for x in dichos if (i := _nombra(texto, x)) >= 0]:
            sale.append((min(hay), dia, f["id"]))
        elif suya and f["estado"] != "apartada" and dia[:4] == str(año) and (int(dia[5:7] or 0) + 2) // 3 == t:
            suyas.append((dia, f["id"]))
    if sale:
        return (max if texto.startswith("¿Repetida?") else min)(sale)[2]
    return min(suyas)[1] if suyas else None


def _mal_escrito(p, t):
    """En qué lista está lo mal escrito de ese trimestre (0: lo que es de todo el año)."""
    return next((e["lista"] for e in p.get("errores", ()) if e["t"] == t and (not t or e["grave"]) and e["lista"] != "participes"), "")


def _t_del_año(texto, p):
    """Un aviso del año que se arregla en un trimestre: en el de la primera línea de la que habla o, si no se sabe, en el último."""
    if texto.startswith("Hay ingresos de más de"):
        suyas = (x for x in p.get("ingresos", ()) if not x["nif"] and x["base"] + x["cuota"] > 3005.06)
    elif texto.startswith("Hay ingresos sin IVA"):
        suyas = (x for x in p.get("ingresos", ()) if not x["cuota"] and not x.get("causa"))
    elif texto.startswith("Para el 190 falta el NIF"):
        suyas = (x for x in p.get("gastos", ()) if x.get("sin_factura") and x.get("retencion") and not x["nif"])
    else:
        suyas = (x for x in p.get("ingresos", ()) if x["nombre"] and x["nombre"] in texto)
    return min((x["t"] for x in suyas), default=4)


def de(texto, año, t, p=None):
    """{"enlace", "texto"} del sitio donde se arregla ese aviso, o None si no hay nada que arreglar o no se sabe dónde. `t`: el trimestre del que es (0, si es
    del año); `p`: lo de `cuentas.preparar`, para encontrar la factura o la línea."""
    p, sitio, campo = p or {}, next((s for patron, s in SABIDOS if patron.match(texto)), ""), ""
    if texto.startswith("Esta versión de "):  # `version.caducidad`
        return {"enlace": "/ayuda#actualizar", "texto": "Cómo se actualiza"}
    if q := rectificar.en_que_trimestre(texto):
        return {"enlace": rectificar.enlace(año, q), "texto": "Ir a corregirlo"}
    if "en «Corregir lo presentado»" in texto and re.search(r"en «Año» \(\d{4}\)|El 390 de \d{4} ya consta", texto):
        return {"enlace": sustitutivas.enlace(año), "texto": "Ir a corregirlo"}
    if sitio == "factura":
        if i := _factura(texto, año, t or 4, p.get("facturas", ())):
            return {"enlace": f"/#{i}", "texto": "Ver la factura"}
        sitio = "ingresos" if texto.startswith("El IVA no sale") else "fondos" if texto.startswith("El suplido") else ""
    if re.match(r"Esta versión de \w+ \(", texto):  # la que caduca (`version.caducidad`)
        return {"enlace": "/ayuda#actualizar", "texto": "Cómo se actualiza"}
    if m := re.match(r"Modelo (349|369)\b", texto):  # el que sale abajo, en su trimestre
        return {"enlace": f"/trimestre#{año}/{t}/{m[1]}", "texto": f"Ver el {m[1]}"} if t else None
    if sitio == "anadir":
        return {"enlace": "/#anadir", "texto": "Añadirla"}
    if re.match(r"Hay (?:un|\d) trimestres? sin marcar|390: hay trimestres sin marcar", texto):
        falta = min(por_marcar(año, p), default=4) if p.get("datos") else next((q for q in (1, 2, 3, 4) if q not in p.get("hecho", ())), 4)
        return {"enlace": f"/trimestre#{año}/{falta}", "texto": "Ir a marcarlo" if texto.startswith("Hay un ") else "Ir a marcarlos"}
    if m := re.match(r"Hay líneas del (\d)T con algo mal escrito", texto):
        t = int(m[1])
        sitio = "gastos" if _mal_escrito(p, t) == "otros" else "ingresos"
    elif texto.startswith("Hay algo mal escrito en"):
        sitio = suya if (suya := _mal_escrito(p, 0)) in ("tratos", "modulos") else "datos"
    if not sitio:
        nombrados = [NOMBRES[x] for x in re.findall("«([^«»]+)»", texto) if x in NOMBRES]
        sitio = next((x for x in nombrados[1:2] if x in DENTRO.get(nombrados[0], ())), nombrados[0]) if nombrados else "datos" if DE_LOS_DATOS.match(texto) else ""
    if not sitio:
        return None
    if sitio == "datos":
        campo = next((c and f"-{c}" for patron, c in CASILLAS if patron.match(texto)), "")
        if campo == "-cese" and (p.get("datos") or {}).get("modulos"):  # quien va en módulos dice allí qué día se dio de baja
            sitio, campo = "modulos", ""
    direccion, nombre = SITIOS[sitio]
    return {"enlace": direccion.format(año=año, t=t or _t_del_año(texto, p)) + campo, "texto": f"Ir a «{nombre}»"}


@quieta
def sitios(b):
    """[{texto, llano, enlace, busca}] de lo que este negocio tiene en «Trimestre», «Año» y «Contabilidad», para ir con Ctrl + K. Los modelos, los que le tocan: de los demás no hay
    nada que enseñar. `busca`: otras palabras con las que se encuentra; con `llano` vacío, no sale en los niveles llanos."""
    from .cuentas import año_por_defecto, con_fichero_390, mirar, mirar_anual, por_defecto, por_el_sii
    from .inicio import nada_que_presentar
    from .libros import RESULTADO
    from .niveles import MODELOS
    from .pasos import TRIMESTRES

    sale = []

    def va(texto, enlace, busca="", llano=None):
        sale.append({"texto": texto, "llano": texto if llano is None else llano, "enlace": enlace, "busca": busca})

    def modelo(n, enlace, cuando, llano="", busca=""):
        va(f"Modelo {n} {cuando}", enlace, f"{MODELOS[n]} {busca}", f"{MODELOS[n]}, {llano or año} (modelo {n})")

    año, t = por_defecto(b=b)
    p = mirar(b, año, t)
    d, meses = p["datos"], f"de {TRIMESTRES[t - 1]} de {año}"
    suyos = [*([] if d["sin_303"] else ["303"]), *(["309"] if p["m309"] else []), *([] if d["sociedad"] else ["131"] if p["actividad_modulos"] else ["130"]),
             *(n[:3] for n, *_ in p["retenciones"]), *(["349"] if p["d349"] else []), *(["369"] if p["m369"].toca and not p["m369"].a_mano else [])]
    for n in () if nada_que_presentar(año, t, p) else suyos:  # antes de empezar o después de cerrar no sale ninguno
        casilla = "pago" if n == "303" and "pago" in p["modelos"][-1][0] else RESULTADO[n]
        modelo(n, f"/trimestre#{año}/{t}/{n}-{casilla}", f"del {t}T de {año}", meses, "retenciones" if n in ("111", "115") else "")
    for k, llano, busca in (("ingresos", "Lo que has cobrado", "ventas cobros"), ("gastos", "", "sueldos nóminas cuota de autónomo"), ("tratos", "", "proveedor lo que se deduce"),
                            ("datos", "Datos de tu negocio", "epígrafe régimen de iva prorrata iban"), *([("caja", "", "")] if p["caja"] else []),
                            *([("participes", "", "")] if d["atribucion"] else []), *([("modulos", "", "")] if d["modulos"] else [])):
        va(f"{SITIOS[k][1]} {'' if k == 'datos' else f'del {t}T de '}{año}", SITIOS[k][0].format(año=año, t=t), busca, f"{llano or SITIOS[k][1]}, {año if k == 'datos' else meses}")
    año = año_por_defecto(b)
    d, aqui, del_año = mirar_anual(b, año)["preparado"]["datos"], f"/anual#{año}", f"de {año}"
    if con_fichero_390(d):
        modelo("390", f"{aqui}/86", del_año)
    if d["atribucion"]:
        modelo("184", f"{aqui}/m184", del_año)
    if not por_el_sii(d):
        modelo("347", f"{aqui}/m347", del_año, busca="operaciones con terceros")
    modelo("190", f"{aqui}/m190", del_año, busca="retenciones nóminas profesionales")
    modelo("180", f"{aqui}/m190", del_año, busca="retenciones alquiler del local")
    va(f"Bienes de inversión, {año}", f"{aqui}/bienes", "amortización amortizar mobiliario ordenador", f"Compras que duran años (bienes de inversión), {año}")
    va("Quién declara, para los ficheros de Hacienda", f"{aqui}/quien", "nombre apellidos teléfono contacto representante", "Tu nombre para Hacienda")
    if d["sociedad"]:
        va(f"Impuesto sobre Sociedades de {año} (200 y 202)", f"/contabilidad#{año}/impuesto", "modelo")
    elif not d["atribucion"]:
        va(f"Renta de {año} (modelo 100)", f"{aqui}/renta", "irpf declaración", f"Tu renta de {año} (modelo 100)")
    if d["modulos"]:
        va("¿Módulos o estimación directa?", f"{aqui}/conviene", "conviene dejar", "¿Te conviene seguir en módulos?")
    va(f"Cerrar {año}: qué falta", f"/contabilidad#{año}/cierre", "cierre lista")
    for cual, texto, busca in _de_la_contabilidad(b, año, d["sociedad"]):  # en los niveles llanos, las cuentas del plan no salen: «IVA» daba cuatro
        va(f"{texto} {año}", f"/contabilidad#{año}/{cual}", busca, "" if cual.startswith("mayor-") else None)
    return sale


def _de_la_contabilidad(b, año, sociedad):
    """[(apartado, cómo se dice, otras palabras)] de «Contabilidad», con el mayor de cada cuenta que se ha usado; nada, si no hay ningún asiento o no se lleva por partida doble."""
    from .partidas import NoSeLleva, llevar

    try:
        asientos = llevar(b, año)["asientos"]
    except NoSeLleva:
        return []
    if not asientos:
        return []
    return [("balance", "Balance de", "activo pasivo patrimonio neto"), ("resultados", "Pérdidas y ganancias de", "cuenta de resultados beneficio pyg"),
            ("sumas", "Sumas y saldos de", "balance de comprobación cuentas"), ("diario", "Libro diario de", "asientos"), ("apertura", "Apertura de", "asiento saldos de otro programa"),
            ("ajustes", "Asientos de ajuste de", "periodificación provisión regularización"),
            *((("cuentas-anuales", "Cuentas anuales de", "registro mercantil"), ("reparto", "Aplicación del resultado de", "reparto dividendo reservas"),
               ("deposito", "Depósito de las cuentas de", "registro mercantil certificación memoria junta")) if sociedad else ()),
            *((f"mayor-{c}", f"{c} {n}, mayor de", "cuenta") for c, n in sorted({(x["cuenta"], x["nombre"]) for a in asientos for x in a["apuntes"]}))]
