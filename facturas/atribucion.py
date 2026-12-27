"""Comunidades de bienes, sociedades civiles y demás entidades en régimen de atribución de rentas (arts. 8.3 y 86 a 90 de la Ley del IRPF).

La entidad no paga por lo que gana: lo reparte entre quienes la forman, y cada uno lo declara en su renta. Presenta, como cualquier negocio,
el IVA (303, 390 o 349), las retenciones que hace (111, 115, 190 y 180) y el 347, y lleva unos solos libros. Lo que cambia:

- El 130 lo presenta cada partícipe, con su NIF y su parte de los ingresos y los gastos desde enero («Obligaciones de los socios…», sede de
  la AEAT): sale uno por cada uno (`modelos_130`), que resta lo que pagó él antes.
- Los gastos de difícil justificación los aplica cada uno a su parte de lo que gana la entidad, con su propio tope (Manual de Renta 2025,
  capítulo 7; en el 184, posiciones 160 a 171).
- Lo que paga uno solo (su cuota de autónomo, con su NIF en «Gastos sin factura») es gasto solo suyo: baja su 130 y su renta, no lo que gana
  la entidad (Manual de Renta 2025, capítulo 10). Sin NIF, lo paga la entidad y se reparte.
- Lo que cobra uno por trabajar en ella (un sueldo con su NIF) no es gasto: le toca a esa persona antes de repartir lo demás (consultas V2034-13 y
  V0385-23 de la DGT).
- Las reducciones del art. 32 las aplica cada uno en su renta (art. 89.1): aquí no hay modelo 100, sino lo que cada uno lleva al suyo.
- En enero la entidad presenta el 184 (`del_año`, `fichero_184`): lo que ha ganado y lo que le toca a cada uno. Y en el mes siguiente a ese
  plazo se lo dice a cada uno por escrito (art. 90.3 de la Ley y 70 del Reglamento): la hoja «Partícipes» del Excel del año.

Se reparte según lo pactado, y si no consta, a partes iguales (art. 89.3). Quien entra o sale a mitad de año cuenta por lo que lleva fecha de
cuando estaba; si cambia la parte de alguien, va en dos filas. Diseño del 184: el de 2025 (Orden HAP/2250/2015, modificada por la
HAC/1430/2025), el que sigue en la sede el 22-dic-2026.

Sin hacer: el 131 de cada uno en módulos (se dice cuánto le toca), las rentas que no son de la actividad (alquileres de capital inmobiliario,
intereses, ventas de bienes, donativos), los partícipes que no son residentes o tienen menos de 14 años y las entidades cuyos miembros son
todos sociedades."""
import re
from datetime import date, timedelta

from .anual import _letras, errores_declarante, identifica, nombre_oficial, nueve_cifras
from .apuntes import con_su_iva
from .comprobar import fecha_escrita, fecha_iso
from .importes import cantidad, nif_extranjero, nif_valido, seguidos, solo_codigo_nif
from .informativas import _Registro
from .libros import _eur
from .terceros import PROVINCIAS
from .trimestre import Modelo, de_antes_130, fin_de, lo_que_falta, no_consta, porcentaje_130, resto_130

# Letra del NIF de una entidad (Orden EHA/451/2008): de quién es y la forma que le toca en «Datos del año» («»: no se sabe, o aquí no se lleva)
LETRAS = {"A": ("una sociedad anónima", "sociedad"), "B": ("una sociedad limitada", "sociedad"), "C": ("una sociedad colectiva", "sociedad"),
          "D": ("una sociedad comanditaria", "sociedad"), "F": ("una cooperativa", "sociedad"),
          "E": ("una comunidad de bienes o una herencia yacente", "atribucion"), "J": ("una sociedad civil", ""),
          "G": ("una asociación o una fundación", ""), "H": ("una comunidad de propietarios", ""), "N": ("una entidad extranjera", ""),
          "P": ("un ayuntamiento u otra corporación local", ""), "Q": ("un organismo público", ""), "R": ("una entidad religiosa", ""),
          "S": ("un órgano de la Administración", ""), "U": ("una unión temporal de empresas", ""),
          "V": ("otra clase de entidad (una sociedad agraria de transformación, una agrupación…)", ""),
          "W": ("la sucursal de una empresa de fuera", "")}
CAMPOS = ("nif", "nombre", "parte", "desde", "hasta", "beneficio_anterior", "domicilio", "provincia")
MAXIMO = 60  # filas de partícipes que se guardan
REDONDEO = 0.11  # lo que las partes pueden apartarse de 100 por escribirlas redondeadas (33,3 % tres veces): se ajustan


def es_persona(nif):
    return bool(re.match(r"[\dXYZKLM]", nif))


def forma_de(nif):
    """La forma que le toca a un negocio nuevo por su NIF: «» (una persona, o no se sabe), «sociedad» o «atribucion»."""
    nif = solo_codigo_nif(nif or "")
    return LETRAS[nif[0]][1] if nif_valido(nif) and nif[0] in LETRAS else ""


def avisos_forma(nif, forma):
    """Si la forma elegida no puede ser la de ese NIF: saldrían impuestos que no le tocan y faltarían los suyos."""
    from .apuntes import FORMAS

    nif, persona = solo_codigo_nif(nif or ""), es_persona(nif or "")
    if not nif_valido(nif) or not persona and nif[0] not in LETRAS:
        return []
    que, suya = ("una persona", "") if persona else LETRAS[nif[0]]
    if persona and not forma or suya and suya == forma or nif[0] == "J" and forma:
        return []
    if nif[0] == "J":
        return [("antes", "El NIF del negocio (empieza por J) es de una sociedad civil, y en «Datos del año» pone que es un autónomo. Elige en «Forma» "
                          "si reparte lo que gana entre sus socios (las agrícolas, ganaderas, forestales o de profesionales, y las que no tienen "
                          "personalidad jurídica) o si paga el Impuesto sobre Sociedades (las demás, desde 2016): un 130 a nombre de la sociedad no se "
                          "presenta en ningún caso.")]
    if not suya and not persona:
        return [("antes", f"El NIF del negocio (empieza por {nif[0]}) es de {que}: aquí se llevan autónomos, sociedades y comunidades de bienes. El IVA y "
                          "las retenciones valen; lo demás que salga (el 130, la renta, el Impuesto sobre Sociedades), no.")]
    letra = "El NIF del negocio es el de una persona" if persona else f"El NIF del negocio (empieza por {nif[0]}) es de {que}"
    return [("antes", f"{letra}, y en «Datos del año» pone «{FORMAS.get(forma, forma)}». Elige «{FORMAS[suya]}» en «Forma»: con la otra salen impuestos "
                      "que no le tocan y faltan los suyos.")]


# ---------------------------------------------------------------- quiénes la forman y qué parte tiene cada uno


def limpiar(crudo, texto):
    """Los partícipes que manda la pantalla: solo los campos conocidos, como texto; una fila vacía no es nadie."""
    if not isinstance(crudo, list) or any(not isinstance(x, dict) for x in crudo):
        raise ValueError("se esperaban los partícipes")
    filas = ({c: texto(x.get(c, "")) for c in CAMPOS} for x in crudo[:MAXIMO])
    return [x for x in filas if any(x.values())]


def leer(filas, año):
    """([{nif, nombre, beneficio_anterior, domicilio, provincia, clave, tramos, iguales}], errores): una persona por NIF. `tramos`: [(desde,
    hasta, su tanto por ciento o None)], los días de ese año en que tuvo esa parte. `iguales`: nadie ha escrito su parte (art. 89.3)."""
    personas, errores = {}, []
    iguales = bool(filas) and not any(x.get("parte") for x in filas)
    for i, x in enumerate(filas):
        def mal(campo, texto, grave=True):
            errores.append({"lista": "participes", "t": 0, "fila": i, "campo": campo, "texto": texto, "grave": grave})

        nif = solo_codigo_nif(x.get("nif", ""))
        if not nif:
            mal("nif", "falta su NIF", False)
        elif not nif_valido(nif):
            mal("nif", "tiene que ser su NIF español" if nif_extranjero(nif) else "el NIF no es válido", False)
        parte = None if iguales else _parte(x.get("parte", ""))
        if not iguales and (parte is None or not 0 < parte <= 100):
            mal("parte", "su parte es un tanto por ciento, de 0 a 100 (o una fracción, como 1/3)" if x.get("parte") else "falta su parte")
            parte = 0
        dias = {"desde": f"{año}-01-01", "hasta": f"{año}-12-31"}
        for c in dias:
            if x.get(c):
                dia = fecha_iso(x[c])
                if dia and dia[:4] == str(año):
                    dias[c] = dia
                else:
                    mal(c, f"tiene que ser un día de {año}: si lo fue el año entero, déjalo en blanco")
        if dias["desde"] > dias["hasta"]:
            mal("hasta", "es antes de que entrara")
        anterior = cantidad(x["beneficio_anterior"]) if x.get("beneficio_anterior") else None
        if x.get("beneficio_anterior") and anterior is None:
            mal("beneficio_anterior", f"«{x['beneficio_anterior']}» no es un número")
        clave = nif or f"fila {i + 1}"
        p = personas.setdefault(clave, {"nif": nif, "clave": clave, "nombre": "", "domicilio": "", "provincia": "", "beneficio_anterior": None,
                                        "tramos": [], "iguales": iguales})
        for c in ("nombre", "domicilio", "provincia"):
            p[c] = p[c] or x.get(c, "")
        p["beneficio_anterior"] = anterior if p["beneficio_anterior"] is None else p["beneficio_anterior"]
        p["tramos"].append((dias["desde"], dias["hasta"], parte))
    return list(personas.values()), errores


def _parte(v):
    """«50», «33,33 %» o «1/3» → tanto por ciento; None si no se entiende."""
    v = str(v or "").replace("%", "").strip()
    if m := re.fullmatch(r"(\d{1,4})\s*/\s*(\d{1,4})", v):
        return 100 * int(m[1]) / int(m[2]) if int(m[2]) else None
    return cantidad(v) if v else None


def llamarlo(x):
    """«Pérez García, Ana» → «Ana Pérez García»; sin nombre, su NIF."""
    apellidos, coma, nombre = x["nombre"].partition(",")
    return f"{nombre.strip()} {apellidos.strip()}".strip() if coma else x["nombre"] or x["nif"] or "sin nombre"


def _escritas(personas, dia):
    return [sum(1 if parte is None else parte for desde, hasta, parte in x["tramos"] if desde <= dia <= hasta) for x in personas]


def partes(personas, dia):
    """La parte de cada uno ese día, en tanto por uno: la escrita (ajustada si solo le falta el redondeo) o, si no hay ninguna, la misma para
    todos los que estaban."""
    suyas = _escritas(personas, dia)
    suma = sum(suyas)
    entre = suma if suma and (personas[0]["iguales"] or abs(suma - 100) <= REDONDEO) else 100
    return [n / entre for n in suyas]


def cambios(personas, año):
    """Los días del año en que empieza un reparto distinto: el 1 de enero y cada vez que alguien entra, sale o cambia de parte."""
    dias = {f"{año}-01-01"} | {desde for x in personas for desde, _, _ in x["tramos"]}
    dias |= {(date.fromisoformat(hasta) + timedelta(1)).isoformat() for x in personas for _, hasta, _ in x["tramos"]}
    return sorted(d for d in dias if d[:4] == str(año))


def fija(personas, i, año):
    """Su parte (en tanto por uno) si ha sido la misma todo el año; None si no."""
    suyas = {round(partes(personas, d)[i], 6) for d in cambios(personas, año)}
    return partes(personas, f"{año}-01-01")[i] if len(suyas) == 1 else None


def tanto(n):
    return f"{round(100 * n, 4):g} %".replace(".", ",")


def repartir(personas, importes):
    """[lo que le toca a cada uno] de [(día, importe)], al céntimo y sin que sobre ni falte: lo que se redondea en uno lo recoge el siguiente."""
    por_dia, suyos = {}, [0.0] * len(personas)
    for dia, n in importes:
        por_dia[dia] = por_dia.get(dia, 0) + n
    for dia, n in por_dia.items():
        for i, parte in enumerate(partes(personas, dia)):
            suyos[i] += n * parte
    sale, exacto, va = [], 0.0, 0.0
    for n in suyos:
        exacto += n
        hasta = round(exacto, 2) + 0.0
        sale.append(round(hasta - va, 2) + 0.0)
        va = hasta
    return sale


def apartar(otros, personas):
    """({clave: lo que paga él solo}, {clave: lo que cobra por trabajar}, las demás) de «Gastos sin factura»: lo que lleva el NIF de uno de
    los que la forman no es gasto de la entidad."""
    suyos, trabajo, demas, claves = {}, {}, [], {x["nif"] for x in personas if x["nif"]}
    for x in otros:
        if x["nif_perceptor"] not in claves:
            demas.append(x)
        else:
            (trabajo if x["concepto"] in ("G04", "G10") else suyos).setdefault(x["nif_perceptor"], []).append(x)
    return suyos, trabajo, demas


# ---------------------------------------------------------------- el 130 de cada uno


def _dia(x, año):
    return x["fecha"] if (x.get("fecha") or "")[:4] == str(año) else f"{año}-{3 * min(x['t'], 4):02d}-28"


def _lineas(año, p, hasta=5):
    """[(día, importe)] de los ingresos, los gastos y las retenciones de la entidad hasta ese trimestre, lo mismo que suma
    `trimestre.modelo_130`. Con `hasta` 5, el año entero: también lo que entró con los cuatro trimestres ya presentados."""
    ventas = [x for x in p["ingresos"] if x["t"] <= hasta and not x.get("vendido")]
    ingresos = [(_dia(x, año), x["ingreso"]) for x in (con_su_iva(ventas) if p["datos"]["recargo"] or p["datos"]["agricola"] else ventas)]
    gastos = [(_dia(x, año), x["gasto"]) for x in p["gastos"] + p.get("tardios", []) if x["t"] <= hasta and not x.get("de_antes")]
    if p.get("regularizacion") and hasta >= 4:  # la de la prorrata: gasto si al final se deduce menos; si más, va restando
        gastos.append((f"{año}-12-31", -(p["regularizacion"].get("43", 0) + p["regularizacion"].get("44", 0))))
    return ingresos, gastos, [(_dia(x, año), x["retencion"]) for x in ventas if x.get("retencion")]


def _por_trabajar(personas, trabajo, año, hasta=5):
    """[lo que le toca de más (o de menos) a cada uno] por lo que cobran por trabajar en la entidad: lo suyo menos su parte de lo de todos."""
    lineas = [x for suyas in trabajo.values() for x in suyas if x["t"] <= hasta]
    de_todos = repartir(personas, [(_dia(x, año), x["gasto"]) for x in lineas])
    return [round(sum(x["gasto"] for x in trabajo.get(p["nif"], ()) if x["t"] <= hasta) - n, 2) + 0.0 for p, n in zip(personas, de_todos)]


def esta(x, año, q):
    """Si ha estado en la entidad algún día de ese trimestre: antes de entrar y después de salir no presenta su 130."""
    return any(desde <= f"{año}-{3 * q:02d}-31" and hasta >= f"{año}-{3 * q - 2:02d}-01" for desde, hasta, _ in x["tramos"])


def modelos_130(año, t, personas, p, suyos, trabajo):
    """{clave: {trimestre: su 130}} de los trimestres hasta `t` en que ha estado. `p`: lo de `cuentas.preparar` (ingresos, gastos, datos,
    regularizacion, se_sabe y hecho, con lo que cada uno presentó en «participes»). Solo de quien es una persona: a una sociedad le llega a su
    Impuesto sobre Sociedades. Los de un trimestre en que no hay que presentarlo (`p["no_toca"]`, `pagos_130`) llevan `no_toca`."""
    from .pagos_130 import agraria

    datos, sale, del_campo, faltan = p["datos"], {}, agraria(p["datos"]), {}
    pct = porcentaje_130(año, datos["cifra_negocios"])
    for q in range(1, t + 1):
        lineas = _lineas(año, p, q)
        reparto = [repartir(personas, x) for x in lineas]
        hasta_antes = [repartir(personas, x) for x in _lineas(año, p, q - 1)]
        de_mas, fin = _por_trabajar(personas, trabajo, año, q), f"{año}-{3 * q:02d}-{30 if q in (2, 3) else 31}"
        for i, x in enumerate(personas):
            if x["nif"] and not es_persona(x["nif"]) or not esta(x, año, q):
                continue
            m, parte = Modelo(), fija(personas, i, año)
            for casilla, que, todo, suyo in zip(("01", "02", "06"), ("los ingresos", "los gastos", "las retenciones"), lineas, reparto):
                if suyo[i]:
                    total = _eur(round(sum(n for _, n in todo), 2))
                    como = f"El {tanto(parte)} de {que} de la comunidad ({total})" if parte else f"Su parte de {que} de la comunidad ({total}), por fechas"
                    m.sumar(casilla, {"fecha": fin, "numero": "", "nombre": como, "de": "Reparto entre quienes la forman"}, suyo[i])
            if de_mas[i]:
                m.sumar("01", {"fecha": fin, "numero": "", "de": "Reparto entre quienes la forman",
                               "nombre": "Lo que cobra por trabajar en ella, menos su parte de lo que cobran todos por eso"}, de_mas[i])
            for y in suyos.get(x["nif"], ()):
                if y["t"] <= q:
                    m.sumar("02", y, y["gasto"])
            if del_campo:  # va por lo cobrado en el trimestre: su parte desde enero menos la que llevaba en el anterior
                for casilla, j, que in (("08", 0, "los ingresos"), ("10", 2, "las retenciones")):
                    if n := round(reparto[j][i] - hasta_antes[j][i], 2):
                        m.sumar(casilla, {"fecha": fin, "numero": "", "nombre": f"Su parte de {que} del trimestre", "de": "Reparto entre quienes la forman"}, n)
            # los trimestres de antes: lo que presentó él, si se sabe
            c = p["hecho"].get(q) or {}
            suyo_ya = (c.get("participes") or {}).get(x["clave"]) if c.get("externo") else None
            de_antes = de_antes_130([(v, (h.get("participes") or {}).get(x["clave"], {}), bool(h.get("externo")))
                                     for j, v in sorted(sale.get(x["clave"], {}).items()) if not v.no_toca for h in [p["hecho"].get(j) or {}]], suyo_ya)
            # y lo que declaró con otro programa y aquí no está (`trimestre.lo_que_falta`)
            m.falta = falta = faltan.get(x["clave"], {})
            for casilla in ("01", "02", "06") if falta else ():
                m.sumar(casilla, {"fecha": fin_de(año, falta["hasta"]), "numero": "", "nombre": "Lo presentado con otro programa que no está en la carpeta",
                                  "de": f"Justificante de su 130 del {falta['hasta']}T"}, falta[casilla])
            sale.setdefault(x["clave"], {})[q] = resto_130(m, año, q, de_antes, x["beneficio_anterior"], pct, datos["normal"],
                                                           round(reparto[0][i] - reparto[1][i] + falta.get("01", 0) - falta.get("02", 0), 2), del_campo)
            m.no_toca = p["no_toca"].get(q, "")
            m.sin_saber = no_consta(m, bool((c.get("participes") or {}).get(x["clave"])), c.get("sin_nada"), p["se_sabe"])
            if c.get("externo") and (n := lo_que_falta(año, q, suyo_ya, m, datos["normal"], p["ingresos"], p["gastos"])):
                faltan[x["clave"]] = {k: round(falta.get(k, 0) + n[k], 2) for k in n} | {"hasta": q}
    return sale


def del_trimestre(p, t):
    """[(persona, su 130)] de ese trimestre, de lo que da `cuentas.preparar`: de quienes han estado en él y tienen que presentarlo."""
    hay = [(x, p["130s"].get(x["clave"], {}).get(t)) for x in p["participes"]]
    return [(x, m) for x, m in hay if m is not None and not m.no_toca]


def presentados(p):
    """{clave: {trimestre: su 130}} de los que hay que presentar."""
    return {k: {q: m for q, m in suyos.items() if not m.no_toca} for k, suyos in p["130s"].items()}


def a_pagar(p, t):
    """Lo que pagan entre todos por el 130 de ese trimestre: el negativo de uno no le resta a otro."""
    suyos = [m["19"] for _, m in del_trimestre(p, t)]
    return round(sum(n for n in suyos if n > 0), 2) or round(sum(suyos), 2)


def del_131(personas, año, t, irpf):
    """[(persona, su parte)] del 131 de toda la actividad."""
    return list(zip(personas, repartir(personas, [(f"{año}-{3 * t:02d}-28", irpf.get("13", 0))])))


def avisos(año, t, nif, personas, p, suyos, trabajo, de_modulos=None):
    """[(gravedad, texto)] de lo que falta para repartir bien y de lo que hay que saber. `de_modulos`: el 131 de toda la actividad."""
    from .libros import actividad

    a, datos = [], p["datos"]
    codigo = actividad(datos["epigrafe"], datos["actividad"])[0] if datos["epigrafe"] or datos["actividad"] else ""
    if not personas:
        return [("antes", "Falta decir quiénes forman la comunidad y qué parte tiene cada uno (en «Datos del año», «Quiénes la forman»): el pago a cuenta de la "
                          "renta (130) lo presentan ellos, cada uno con su parte, y no la comunidad.")]
    if len(personas) == 1:
        a.append(("antes", "En «Quiénes la forman» solo hay una persona: una comunidad de bienes o una sociedad civil es de dos o más."))
    malos = [(d, n) for d in cambios(personas, año) if abs((n := sum(_escritas(personas, d))) - 100) > REDONDEO] if not personas[0]["iguales"] else []
    if malos:
        dia, suma = malos[0]
        a.append(("antes", f"Las partes de quienes forman la comunidad suman {round(suma, 4):g} %".replace(".", ",") +
                  (f" el {fecha_escrita(dia)}" if len(cambios(personas, año)) > 1 else "") +
                  " y tienen que sumar 100: corrígelas en «Datos del año», «Quiénes la forman»."))
    if personas[0]["iguales"] and len(personas) > 1:
        a.append(("ojo", "No se ha escrito qué parte tiene cada uno: se reparte a partes iguales, que es lo que vale si no consta otra cosa (art. 89.3 de la Ley "
                         "del IRPF)."))
    if sin := [llamarlo(x) for x in personas if not nif_valido(x["nif"])]:
        a.append(("antes", f"Falta el NIF de {seguidos(sin)} (o está mal escrito), en «Quiénes la forman»: su 130 va con él."))
    empresas = [llamarlo(x) for x in personas if x["nif"] and not es_persona(x["nif"])]
    if empresas and (datos["modulos"] or datos["recargo"] or not datos["normal"]):
        a.append(("antes", f"{seguidos(empresas)} no {'es una persona' if len(empresas) == 1 else 'son personas'}: con una sociedad entre quienes la forman no se puede "
                           "estar en estimación directa simplificada, en módulos ni en recargo de equivalencia. Elige «Estimación directa normal» en «Datos "
                           "del año»."))
    elif empresas:
        una = len(empresas) == 1
        a.append(("ojo", f"{seguidos(empresas)} no presenta{'' if una else 'n'} 130: lo que le{'' if una else 's'} toca va a su Impuesto sobre Sociedades."))
    if de_modulos is None:
        no_toca = bool(p["no_toca"].get(t))
        a.append(("ojo", "Comunidad de bienes o sociedad civil: el IVA y las retenciones los presenta ella; el 130 (el pago a cuenta de la renta), cada uno de los "
                         "que la forman, con su NIF y su parte. " + ("Este trimestre no le toca a nadie, por esta actividad." if no_toca else
                         "Sale abajo, uno por persona. Quien tenga además otro negocio presenta uno solo, con lo de los dos.")))
        sin = [] if no_toca else [llamarlo(x) for x in personas if x["beneficio_anterior"] is None and (not x["nif"] or es_persona(x["nif"]))]
        if sin:
            a.append(("ojo", f"Lo que ganó cada uno el año pasado con sus negocios (en «Quiénes la forman») no está escrito: falta el de {seguidos(sin)}. Si fueron 12.000 € "
                             "o menos, su 130 baja entre 25 y 100 € (casilla 13)."))
    else:
        a.append(("antes", "Módulos en una comunidad de bienes: el 131 que sale es el de toda la actividad, y no se presenta así. Cada uno presenta el suyo con su "
                           f"parte: {'; '.join(f'{llamarlo(x)}, {_eur(n)}' for x, n in del_131(personas, año, t, de_modulos))}. Hazlos en la sede: aquí no "
                           "se prepara su fichero."))
    if any(x["concepto"] in ("G45", "G46", "G47", "G48") and x["t"] <= t for x in p["gastos"]):
        a.append(("ojo", "La cuota de autónomo sin NIF (no dice de quién es) cuenta como gasto de la comunidad y se reparte entre todos. Si cada uno paga la suya, apúntala "
                         "en «Gastos sin factura» con su NIF y es gasto solo suyo (si salió del banco de la comunidad, allí «No es un gasto»)."))
    if cobran := {k: [x for x in v if x["t"] == t] for k, v in trabajo.items() if any(x["t"] == t for x in v)}:
        dicho = "; ".join(f"{llamarlo(x)}, {_eur(sum(y['gasto'] for y in cobran[x['nif']]))}" for x in personas if x["nif"] in cobran)
        a.append(("ojo", "Lo que cobra por trabajar en la comunidad quien la forma no es un gasto: le toca a esa persona antes de repartir lo demás. Así se ha contado: "
                         f"{dicho}."))
        if any(x["retencion"] for v in cobran.values() for x in v):
            a.append(("antes", "Hay un sueldo con retención de uno de los que forman la comunidad: no es un sueldo de verdad, y no lleva retención ni va en el 111. "
                               "Quítasela en «Gastos sin factura»."))
    if solo_codigo_nif(nif)[:1] == "J" and codigo in ("A01", "A03"):
        a.append(("revisa", "Una sociedad civil con una actividad mercantil (comercio, hostelería, industria, servicios que no son de profesionales) paga el "
                            "Impuesto sobre Sociedades desde 2016 si tiene personalidad jurídica (si se constituyó como tal ante Hacienda). Compruébalo y, si "
                            "es así, elige «Sociedad» en «Forma»."))
    return a


# ---------------------------------------------------------------- el año: lo que le toca a cada uno y el 184

# Las casillas de la renta (`renta.actividad_directa`) que van a cada gasto del 184: (posiciones, cómo se llama, casillas); el último, lo demás
GASTOS_184 = (((266, 277), "personal", ("0184", "0185", "0186", "0187", "0188", "0190", "0195", "0196", "0197")), ((278, 289), "consumos", ("0181", "0182", "0183")),
              ((290, 301), "tributos", ("0205", "0206")), ((302, 313), "alquileres y cánones", ("0192",)), ((314, 325), "reparaciones", ("0193",)),
              ((326, 337), "servicios de profesionales", ("0199",)), ((338, 349), "suministros", ("0194", "0198")),
              ((350, 361), "gastos financieros", ("0203",)), ((362, 373), "amortizaciones", ("0208",)), ((374, 385), "provisiones", ("0219",)),
              ((386, 395), "otros gastos", ("0191", "0200", "0202", "0214", "0217")))
REGIMENES = {"1": "Estimación directa normal", "2": "Estimación directa simplificada", "3": "Estimación objetiva (módulos)"}
# el código de la actividad en los libros registro → el del 184 (1 mercantil, 2 agrícola o ganadera, 3 otra no mercantil, 4 artística o deportiva,
# 5 los demás profesionales) y la actividad principal de la entidad (1 empresarial, 2 profesional, 3 inmuebles)
ACTIVIDAD_184 = {"A01": ("1", "3"), "A02": ("2", "1"), "B01": ("2", "1"), "B02": ("2", "1"), "B03": ("3", "1"), "B04": ("3", "1"), "B05": ("3", "1"),
                 "B06": ("3", "1"), "A04": ("4", "2"), "A05": ("5", "2")}


def del_año(b, año, p):
    """Lo que ha ganado la entidad en el año y lo que le toca a cada uno, como va en el 184. `p`: lo de `cuentas.preparar` del 4.º trimestre.
    En cada uno: `atribuido` (su parte de lo que gana, con lo de trabajar en ella), `dificil` (su parte de los gastos de difícil justificación),
    `importe` (uno menos otro: lo que va en el 184), `propios` (lo que ha pagado él solo) y `suyo` (lo que le queda para su renta)."""
    from . import renta
    from .almacen import Almacen
    from .apuntes import negocios
    from .ficheros_aeat import arrendador_urbano, datos_actividad

    datos, personas = p["datos"], p["participes"]
    _, codigo, epigrafe = datos_actividad(datos)
    fin, limite = f"{año}-12-31", None
    ingresos, gastos, retenciones = _lineas(año, p)
    r = {"regimen": "3" if datos["modulos"] else "1" if datos["normal"] else "2", "epigrafe": re.sub(r"\D", "", epigrafe)[:4],
         "cifra": negocios(p["ingresos"]), "ingresos": 0, "gastos": 0, "detalle": {}, "urbano": arrendador_urbano(datos)}
    r["actividad"], r["principal"] = ACTIVIDAD_184.get(codigo, ("1", "1"))
    if datos["modulos"]:
        if not p["actividad_modulos"]:
            raise ValueError("en módulos sale de la actividad elegida en «Datos del año» > «Módulos», y no hay elegida ninguna de las que se calculan")
        c, _ = renta.actividad_modulos(p, año, p["bienes"])
        r["neto"], previo = c["1479"], c["1465"]
        dias = [(date(año, 1, 1) + timedelta(n)).isoformat() for n in range((date(año, 12, 31) - date(año, 1, 1)).days + 1)]
        suyos, previos = (repartir(personas, [(d, n / len(dias)) for d in dias]) for n in (r["neto"], previo))  # es del año entero: por días
    else:
        c, _, limite = renta.actividad_directa(p, año, variacion=Almacen(b).variacion(año))
        r |= {"ingresos": c["0180"], "gastos": c["0218"], "neto": round(c["0180"] - c["0218"], 2)}
        r["detalle"] = {que: round(sum(c.get(k, 0) for k in casillas), 2) for _, que, casillas in GASTOS_184}
        lineas = ingresos + [(d, -n) for d, n in gastos]
        lineas.append((fin, r["neto"] - sum(n for _, n in lineas)))  # lo que no es de ningún día (la variación de existencias), al acabar
        suyos, previos = repartir(personas, lineas), [0] * len(personas)
    r["retenciones"] = round(sum(n for _, n in retenciones), 2)
    de_ret, de_mas, r["socios"] = repartir(personas, retenciones), _por_trabajar(personas, p["trabajo"], año), []
    # su parte el último día que estuvo; las de quienes siguen a 31 de diciembre suman 100 también con cuatro decimales
    al_acabar = repartir(personas, [(fin, 10_000)]) if personas else []
    for i, x in enumerate(personas):
        ultimo = max(hasta for _, hasta, _ in x["tramos"])
        dificil = round(min(limite[1], max(0, suyos[i]) * limite[0] / 100), 2) if limite else 0
        atribuido, propios = round(suyos[i] + de_mas[i], 2), round(sum(y["gasto"] for y in p["propios"].get(x["nif"], ())), 2)
        r["socios"].append({k: x[k] for k in ("nif", "nombre", "clave", "domicilio", "provincia")} | {
            "parte": round(al_acabar[i] / 100 if ultimo == fin else 100 * partes(personas, ultimo)[i], 4), "sigue": ultimo == fin,
            "dias": sum((date.fromisoformat(h) - date.fromisoformat(d)).days + 1 for d, h, _ in x["tramos"] if d <= h),
            "neto": suyos[i], "trabajo": de_mas[i], "atribuido": atribuido, "dificil": dificil, "importe": round(atribuido - dificil, 2), "previo": previos[i],
            "retencion": de_ret[i], "propios": propios, "suyo": round(atribuido - dificil - propios, 2), "cambia": fija(personas, i, año) is None})
    return r


def avisos_184(año, r):
    """[(gravedad, texto)] del 184 para el resumen del año. `r`: lo de `del_año`."""
    from .resumen import habil

    fin = habil(date(año + 1, 1, 31))
    a = [("ojo", f"Modelo 184: la comunidad lo presenta en enero (hasta el {fecha_escrita(fin.isoformat())}), con lo que ha ganado y lo que le toca a cada uno. En el mes "
                 "siguiente hay que decírselo a cada uno por escrito, para su renta: vale la hoja «Partícipes» del Excel del año.")]
    if cambian := [llamarlo(x) for x in r["socios"] if x["cambia"]]:
        a.append(("revisa", f"Modelo 184: la parte de {seguidos(cambian)} ha cambiado durante el año. Va la del último día que estuvo, con lo que le toca por fechas; Hacienda no "
                            "dice en ningún sitio cómo se declara: compruébalo antes de presentarlo."))
    return a


def errores_184(quien, r):
    """Lo que falta para el fichero del 184. `quien`: lo de `cuentas._declarante`; `r`: lo de `del_año`."""
    mal, socios = errores_declarante(quien), r["socios"]
    if not socios:
        return mal + ["Falta decir quiénes forman la comunidad (en «Trimestre», «Datos del año»)."]
    if not quien.get("representante", "").strip() or not nif_valido(quien.get("nif_representante", "")):
        mal.append("Falta quién representa a la comunidad, con su NIF (en «Quién declara»).")
    if all(x["nif"] and not es_persona(x["nif"]) for x in socios):
        mal.append("Todos los que la forman son sociedades: lo que gana se calcula con las normas del Impuesto sobre Sociedades (clave H), que aquí no se hace.")
    if abs(sum(x["parte"] for x in socios if x["sigue"]) - 100) > 0.001:
        mal.append("Las partes de quienes la forman a 31 de diciembre no suman 100.")
    for x in socios:
        falta = [que for que, bien in (("su NIF", nif_valido(x["nif"])), ("su nombre", x["nombre"].strip()), ("su domicilio", x["domicilio"].strip()),
                                       ("su provincia", x["provincia"] in PROVINCIAS)) if not bien]
        if es_persona(x["nif"]) and x["nombre"].strip() and "," not in x["nombre"]:
            falta.append("sus apellidos separados del nombre («Apellidos, Nombre»)")
        if falta:
            mal.append(f"De {llamarlo(x)} falta {seguidos(falta)} (en «Trimestre», «Datos del año», «Quiénes la forman»).")
    mal += [f"Los gastos de {que} del año suman menos que cero, y en el 184 van sin signo: míralos antes." for que, n in r["detalle"].items() if n < 0]
    if r["retenciones"] < 0 or any(x["retencion"] < 0 for x in socios):
        mal.append("Las retenciones del año suman menos que cero, y en el 184 van sin signo: míralas antes.")
    return mal


def _signo(x, donde, n):
    """Un importe con su signo delante: «N» si es negativo."""
    x.pon(donde[0], donde[0], "N" if n < 0 else " ")
    x.importe(donde[0] + 1, donde[1], n)


def _blanco(año, nif, otro, nombre, hoja, ceros):
    """Un registro de tipo 2 con lo de siempre puesto; `ceros`: las posiciones de números, que sin contenido van a cero."""
    x = _Registro()
    for desde, hasta in ceros:
        x.numero(desde, hasta, 0)
    x.pon(1, 26, f"2184{año}" + nif.rjust(9, "0") + otro.rjust(9, "0"))
    x.pon(36, 76, nombre + hoja)
    return x


def fichero_184(año, quien, r, sustituye=None):
    """Bytes del fichero, sin que falte nada (`errores_184`): el declarante, lo de la entidad (lo ganado y las retenciones) y lo de cada uno. `sustituye`:
    `anual.identifica`."""
    from .ficheros_aeat import NoSeHace

    nif, nombre = quien["nif"], nombre_oficial(quien["nombre"], quien["nif"])
    if r["cifra"] < 0:
        raise NoSeHace("las ventas del año suman menos que cero.")
    ret = "02" if r["urbano"] else "03"  # retenciones: por alquilar inmuebles urbanos, o por las demás actividades

    def entidad(clave):
        x = _blanco(año, nif, nif, nombre, "E", ((82, 87), (117, 150), (152, 176), (178, 195), (197, 245), (266, 395), (397, 500)))
        x.pon(77, 79, clave)
        return x

    def socio(s, clave):
        x = _blanco(año, nif, s["nif"], nombre_oficial(s["nombre"], s["nif"]), "S", ((97, 119), (160, 173), (195, 215), (217, 229)))
        x.pon(77, 78, s["provincia"])
        x.pon(81, 82, "1" + ("X" if s["sigue"] else " "))  # 1: residente
        x.numero(83, 85, s["dias"])
        x.numero(86, 92, round(s["parte"] * 10000))
        x.pon(93, 95, clave)
        x.pon(120, 159, _letras(s["domicilio"], 40))
        return x

    x = entidad("D01")
    x.pon(82, 83, r["regimen"] + r["actividad"])
    x.pon(84, 87, (r["epigrafe"] or "").rjust(4, "0"))
    if r["regimen"] != "3":  # en módulos solo va el rendimiento neto
        _signo(x, (151, 164), r["ingresos"])
        x.importe(165, 176, r["gastos"])
        for (desde, hasta), que, _ in GASTOS_184:
            x.importe(desde, hasta, r["detalle"][que])
    _signo(x, (177, 190), r["neto"])
    entidades, socios = [x], []
    if r["retenciones"]:
        x = entidad("K" + ret)
        x.importe(233, 244, r["retenciones"])
        entidades.append(x)
    for s in r["socios"]:
        x = socio(s, "D0" + r["regimen"])
        _signo(x, (96, 108), s["importe"])
        x.importe(160, 171, s["dificil"])
        x.importe(203, 215, s["previo"])
        socios.append(x)
        if s["retencion"]:
            x = socio(s, "K" + ret)
            _signo(x, (96, 108), s["retencion"])
            socios.append(x)
    c = _Registro()
    c.pon(1, 17, f"1184{año}" + nif.rjust(9, "0"))
    c.pon(18, 57, nombre)
    c.pon(58, 67, "T" + nueve_cifras(quien["telefono"]))
    c.pon(68, 107, _letras(quien["contacto"].replace(",", " "), 40))
    c.pon(108, 135, identifica("184", año, sustituye))
    c.numero(136, 144, len(socios))
    yacente = re.search(r"\bherencia yacente\b", quien["nombre"], re.I)
    c.pon(145, 147, ("3" if yacente else {"J": "1", "E": "2"}.get(nif[0], "5")) + r["principal"] + "0")
    c.numero(151, 155, 0)
    c.importe(157, 171, r["cifra"])
    c.pon(172, 180, quien["nif_representante"].rjust(9, "0"))
    c.pon(181, 220, nombre_oficial(quien["representante"], quien["nif_representante"]))
    c.numero(221, 229, len(entidades))
    filas = [str(x) for x in (c, *entidades, *socios)]
    assert all(len(f) == 500 for f in filas)
    return "".join(filas).encode("latin-1")
