"""Modelo 349: declaración recapitulativa de operaciones intracomunitarias, con los mismos apuntes que el 303.

Según las instrucciones del modelo de la Agencia Tributaria y el diseño de registro de la Orden EHA/769/2010 (registros de 500 posiciones):
una fila por operador de otro país de la UE y clave de operación, con la suma de las bases del periodo, siempre en positivo.
- E: entregas de bienes a otro país de la UE, exentas por el art. 25 (las emitidas con causa E5).
- S: servicios prestados a empresas de otro país de la UE (emitidas no sujetas por localización, N2, a quien tiene NIF de la UE).
- A: compras de bienes a otro país de la UE (adquisiciones intracomunitarias).
- I: servicios comprados a empresas de otro país de la UE (anuncios, programas…).
Periodo (art. 81.2 del Reglamento del IVA): trimestral mientras las entregas y los servicios prestados (E y S) no pasen de 50.000 € en
el trimestre ni en ninguno de los cuatro anteriores; si pasan en alguno de los anteriores, mensual todo el trimestre. Si se pasan dentro
del trimestre, al final de un mes, una declaración por el mes o los meses transcurridos desde que empezó: al final del primero, la de
ese mes; al final del segundo, la del segundo mes con las del primero y la marca «X» (posición 186 del diseño); al final del tercero, los
tres meses (se declara como el trimestre). Los meses que siguen, mensuales.

Rectificaciones (manual de IVA de la AEAT, cap. 9): lo que rectifica una operación de este mismo periodo se resta (o se suma) sin más. Lo
de un periodo ya declarado va en su propio registro, uno por operador, clave y periodo: la base de todo aquel periodo tal como queda y la
que se había declarado; si ya se había rectificado antes, la última declarada. La línea dice en «rectifica» de cuándo es la operación: lo
emitido, solo (`Emision.ingresos`); un abono recibido, si nombra la factura que corrige y está en la carpeta (`cuentas._abonos_ue`). Sin
saberlo no hay fichero.

Lo que cambia después de presentar (`Historial`): al marcar un trimestre (o un mes) como presentado se guarda qué decía su 349, operación a
operación (`foto`). Si luego una de ellas tiene otro NIF, otra clave u otro importe, o se ha quitado, se rectifica en la primera declaración
sin presentar: con otro NIF u otra clave son dos registros, el que se declaró, que queda en cero, y el bueno, que antes no estaba (mismo manual).
La operación que entonces no iba no es una rectificación (`Historial.faltan`; también la compra que llega con su año presentado, `tardias`): va en una complementaria
de aquel periodo, solo con ella (casilla 121 del diseño) o, si no hubo 349, en el suyo, fuera de plazo. Se avisa, y se prepara en «Corregir lo presentado»
(`rectificar`), hasta que consta que se ha presentado (`con_lo_que_faltaba`). Un abono de lo que sí iba, en cambio, rectifica. De lo que se marcó antes de que esto se
guardara no se sabe qué decía: de eso solo se sabe que no iba lo que llegó después («de_antes»). No se hacen las correcciones del nombre solo, ni otras claves
(triangulares, en consigna), y el que falta entero se hace trimestral.
"""

import copy
import re

from .anual import _letras, nombre_oficial, nueve_cifras, son_bienes
from .importes import nif_ue
from .trimestre import Modelo, casilla_sin_iva

CLAVES = {
    "E": "Entregas de bienes a otro país de la UE",
    "S": "Servicios prestados a empresas de la UE",
    "A": "Compras de bienes en la UE",
    "I": "Servicios comprados en la UE",
}
LIMITE = 50000  # entregas y servicios prestados de un trimestre, sin IVA


def clave_venta(x):
    """E o S si la venta va al 349 (la misma que va a la casilla 59 del 303); None si no."""
    if x.get("cuota") or casilla_sin_iva(x) != "59":
        return None
    return "E" if x["causa"] == "E5" else "S"


def mes_de(x):
    """El mes de la operación dentro de su trimestre; si llegó tarde (de otro trimestre), el primero del suyo."""
    m = int(x["fecha"][5:7]) if x.get("fecha") else 3 * x["t"] - 2
    return m if (m - 1) // 3 + 1 == x["t"] else 3 * x["t"] - 2


def operaciones(t, ingresos, gastos, meses=None):
    """(clave, línea) de lo que va al 349 del trimestre, o solo de esos meses."""
    for x in ingresos:
        if x["t"] == t and (k := clave_venta(x)) and (meses is None or mes_de(x) in meses):
            yield k, x
    for x in gastos:
        # la que llegó con su año presentado («en_el_suyo», `tardias`) no iba en el suyo: lo dice `Historial.faltan`
        if x["t"] == t and x.get("clave") == "09" and not x.get("sin_factura") and not x.get("en_el_suyo") and (meses is None or mes_de(x) in meses):
            yield ("A" if son_bienes(x) else "I"), x


def rectificada(x):
    """(año, mes) de la operación que rectifica esta línea, o None si no lo dice."""
    r = re.match(r"(\d{4})-(\d\d)", x.get("rectifica") or "")
    return (int(r[1]), int(r[2])) if r else None


def quien_es(k, x):
    """La casilla de una operación: «E FR11123456782»."""
    partes = nif_ue(x.get("nif"))
    return f"{k} {''.join(partes) if partes else (x.get('nif') or '?')}"


def _ref(x):
    """Con qué se reconoce una operación aunque le cambien el NIF, la clave o el importe."""
    return str(x.get("id") or x.get("numero") or f"{x.get('fecha')} {x['base']:.2f}")


def foto(año, periodo, m):
    """Lo que dice una declaración, para guardarlo al darla por presentada."""
    suyas = [c for c in m if c not in m.rectificaciones and c not in ("total", "vendido")]
    operadores = {}
    for c in suyas:
        por = operadores[c] = {"nombre": m.nombres.get(c, ""), "lineas": {}}
        for x, n in m.lineas[c]:
            por["lineas"][_ref(x)] = round(por["lineas"].get(_ref(x), 0) + n, 2)
    return {"año": año, "periodo": periodo, "meses": list(m.meses), "operadores": operadores,
            "rectificado": [r | {"nombre": m.nombres.get(r["quien"], ""), "queda": m[c]} for c, r in m.rectificaciones.items()],
            "omitidas": []}  # ya no se usa (`Historial.faltan`), pero la versión anterior no abre un trimestre presentado sin ella


def sin_349(año, t, fotos, de_antes=False):
    """Como `foto`, de los meses de un trimestre presentado de los que no se guardó ningún 349: si luego aparece algo que tenía que ir en él, falta entero."""
    con = {m for p in fotos if p["año"] == año for m in p["meses"]}
    meses = [m for m in (3 * t - 2, 3 * t - 1, 3 * t) if m not in con]
    nada = {"año": año, "operadores": {}, "rectificado": [], "omitidas": [], **({"de_antes": True} if de_antes else {})}
    return [nada | {"periodo": f"{t}T", "meses": meses}] if len(meses) == 3 else [nada | {"periodo": f"{m:02d}", "meses": [m]} for m in meses]


def con_lo_que_faltaba(p, lineas):
    """La foto de una declaración con lo que se ha presentado después, en su complementaria o fuera de plazo: desde ahí, si algo cambia, se rectifica como lo demás."""
    p = copy.deepcopy(p)
    for quien, x in lineas:
        por = p["operadores"].setdefault(quien, {"nombre": x.get("nombre") or "", "lineas": {}})["lineas"]
        por[_ref(x)] = round(por.get(_ref(x), 0) + x["base"], 2)
    return p


class Historial:
    """Lo declarado en los 349 presentados (`fotos`) y lo que de aquello ha cambiado. `cerrado`: el último mes presentado, como año × 12 + mes;
    `lineas(año)`: (ingresos, gastos) de ese año tal como están ahora; `sin`: los periodos presentados en los que no lo hubo, o no se sabe (`sin_349`)."""

    def __init__(self, fotos, cerrado, lineas, sin=()):
        self.fotos, self.cerrado, self.lineas, self.sin = sorted(fotos, key=lambda p: (p["año"], p["meses"][0])), cerrado, lineas, sin
        self._hechas = {}

    def de(self, cuando):
        """La declaración en que fue una operación de ese (año, mes), si se guardó."""
        return next((p for p in self.fotos if p["año"] == cuando[0] and cuando[1] in p["meses"]), None)

    def _operaciones(self, año):
        if año not in self._hechas:
            self._hechas[año] = [(quien_es(k, x), x, mes_de(x)) for t in (1, 2, 3, 4) for k, x in operaciones(t, *self.lineas(año))]
        return self._hechas[año]

    def _suyas(self, p):
        """(las operaciones de aquella declaración, como están ahora; las que no iban en ella)."""
        iban = {(r, n) for o in p["operadores"].values() for r, n in o["lineas"].items()}
        refs, ahora = {r for r, _ in iban}, []
        for quien, x, mes in self._operaciones(p["año"]):
            de = rectificada(x)
            if mes in p["meses"] and not (de and not (de[0] == p["año"] and de[1] in p["meses"])):
                ahora.append((quien, x))
        perdidas = [n for r, n in iban if r not in {_ref(x) for _, x in ahora}]
        estan, nuevas = [], []
        for quien, x in ahora:
            if _ref(x) in refs or p.get("de_antes") and not x.get("tarde") or x["base"] < 0 and rectificada(x) and quien in p["operadores"]:
                estan.append((quien, x))
            elif x["base"] in perdidas:  # la misma, con otro número
                perdidas.remove(x["base"])
                estan.append((quien, x))
            else:
                nuevas.append((quien, x))
        return estan, nuevas

    def faltan(self, año=None):
        """[(su declaración, si la hubo, quién, línea)] de lo que no iba en las ya presentadas (de ese año)."""
        # las versiones de antes lo decían una vez, en el trimestre siguiente, y al presentarlo lo daban por visto: en esas carpetas no se vuelve a decir
        vistas, sale = {tuple(o) for f in self.fotos for o in f.get("omitidas", ())}, []
        for p in (*self.fotos, *self.sin):
            if año in (None, p["año"]):
                estan, nuevas = self._suyas(p)
                hubo = bool(p["operadores"] or p["rectificado"] or estan)
                sale += [(p, hubo, quien, x) for quien, x in nuevas if (p["año"], p["periodo"], _ref(x)) not in vistas]
        return sale

    def _rectificativas(self, p, desde, hasta):
        """Las que rectifican algo de aquella declaración desde otra, entre esos dos meses."""
        for año in range(p["año"], hasta // 12 + 1):
            for quien, x, mes in self._operaciones(año):
                de = rectificada(x)
                if de and de[0] == p["año"] and de[1] in p["meses"] and not (año == p["año"] and mes in p["meses"]) and desde <= año * 12 + mes <= hasta:
                    yield quien, x

    def _queda(self, p, hasta):
        sale, nombres = {}, {}
        for quien, x in [*self._suyas(p)[0], *self._rectificativas(p, 0, hasta)]:
            sale[quien] = round(sale.get(quien, 0) + x["base"], 2)
            nombres.setdefault(quien, x.get("nombre") or "")
        return sale, nombres

    def _ultimo(self, p):
        """Lo último que se declaró de aquel periodo, contando lo que ya se rectificó."""
        sale = {c: round(sum(o["lineas"].values()), 2) for c, o in p["operadores"].items()}
        for f in self.fotos:
            sale |= {r["quien"]: r["queda"] for r in f["rectificado"] if (r["año"], r["periodo"]) == (p["año"], p["periodo"])}
        return sale

    def rectifica(self, año, m):
        """Pone en la declaración `m` lo que tiene que rectificar de las ya presentadas. Si es una de ellas, la deja como se presentó."""
        desde, hasta = año * 12 + m.meses[0], año * 12 + m.meses[-1]
        if hasta <= self.cerrado:
            if suyas := [p for p in self.fotos if p["año"] == año and set(p["meses"]) <= set(m.meses)]:
                self._como_era(m, suyas)
            return
        desde = max(desde, self.cerrado + 1)
        for p in self.fotos:
            queda, nombres = self._queda(p, hasta)
            antes = self._ultimo(p) if desde == self.cerrado + 1 else self._queda(p, desde - 1)[0]
            suyas = [*self._rectificativas(p, desde, hasta)]
            for quien in sorted({*antes, *queda}):
                era, es = antes.get(quien, 0), queda.get(quien, 0)
                if abs(era - es) < .005:
                    continue
                m.nombres.setdefault(quien, nombres.get(quien) or p["operadores"].get(quien, {}).get("nombre", ""))
                lineas = [(x, x["base"]) for q, x in suyas if q == quien]
                _rectificacion(m, quien, p["año"], p["periodo"], era, es, lineas)
        if desde == self.cerrado + 1:
            m.omitidas += self.faltan()

    def _como_era(self, m, suyas):
        era = {}
        for p in suyas:
            for c, o in p["operadores"].items():
                era[c] = round(era.get(c, 0) + sum(o["lineas"].values()), 2)
                m.nombres[c] = o["nombre"]
        for c in [c for c in m if c not in era or abs(m[c] - era[c]) > .005]:
            del m[c], m.lineas[c]
        for c in [c for c in era if c not in m]:
            m.sumar(c, _apunte("Lo que se presentó", f"{suyas[0]['año']}-{m.meses[0]:02d}-01", "349 presentado"), era[c])
        m.rectificaciones, m.sin_saber = {}, []
        for p in suyas:
            for r in p["rectificado"]:
                m.nombres.setdefault(r["quien"], r["nombre"])
                _rectificacion(m, r["quien"], r["año"], r["periodo"], r["antes"], r["queda"], [])


def _apunte(nombre, fecha, de):
    return {"fecha": fecha, "numero": "", "nombre": nombre, "de": de, "sin_factura": True}


def _rectificacion(m, quien, año, periodo, antes, queda, lineas):
    c = f"{quien} {año}-{periodo}"
    m.pop(c, None), m.lineas.pop(c, None)
    m.rectificaciones[c] = {"quien": quien, "año": año, "periodo": periodo, "antes": antes}
    mes = 3 * int(periodo[0]) - 2 if periodo.endswith("T") else int(periodo)
    fecha, de = f"{año}-{mes:02d}-01", f"349 de {año}, {periodo}"
    m.sumar(c, _apunte("Lo declarado entonces", fecha, de), antes)
    for x, n in lineas:
        m.sumar(c, x, n)
    if abs(resto := round(queda - m[c], 2)) > .005:
        m.sumar(c, _apunte("Lo que ha cambiado desde que se presentó", fecha, de), resto)


def modelo_349(t, ingresos, gastos, meses=None, declarado=None, año=None, historial=None):
    """Casilla «clave NIF» → base del trimestre (o solo de esos `meses`), con sus líneas; `total` y `vendido` (lo que cuenta para el
    límite de 50.000 €). `nombres`: casilla → nombre del operador; `meses`: los del periodo.

    `declarado(quién, (año, mes), desde)`: (periodo, base) de lo que se había declarado de un operador en el periodo de ese mes, contando lo
    rectificado antes del mes `desde` de este año; None si no consta (`cuentas._declarado_349`). Con ello, `rectificaciones`: casilla «E
    FR11123456782 2026-1T», con la base que queda, → {quien, año, periodo, antes}; lo que no consta, en `sin_saber`.
    `historial` (con su `año`): con lo que se guardó al presentar, lo que ha cambiado desde entonces; en `omitidas`, lo que no iba (`Historial.faltan`)."""
    m = Modelo()
    m.nombres, m.meses, m.rectificaciones, m.sin_saber, m.omitidas = {}, tuple(meses or (3 * t - 2, 3 * t - 1, 3 * t)), {}, [], []
    for k, x in operaciones(t, ingresos, gastos, meses):
        quien, de = quien_es(k, x), rectificada(x)
        m.nombres.setdefault(quien, x.get("nombre") or "")
        if de and not (de[0] == int(x["fecha"][:4]) and de[1] in m.meses):
            if historial and historial.de(de):  # se rectifica abajo, con lo demás que haya cambiado
                continue
            antes = declarado(quien, de, m.meses[0]) if declarado else None
            if not antes:
                m.sin_saber.append((quien, x))
                continue
            c = f"{quien} {de[0]}-{antes[0]}"
            if c not in m.rectificaciones:
                m.rectificaciones[c] = {"quien": quien, "año": de[0], "periodo": antes[0], "antes": antes[1]}
                m.sumar(c, {"fecha": f"{de[0]}-{de[1]:02d}-01", "numero": "", "nombre": "Lo declarado entonces", "de": f"349 de {de[0]}, {antes[0]}",
                            "sin_factura": True}, antes[1])
            m.sumar(c, x, x["base"])
        else:
            m.sumar(quien, x, x["base"])
    if historial:
        historial.rectifica(año, m)
    # una venta devuelta entera en su mismo periodo se queda en nada: no hay operación que declarar
    m.operadores = sorted(c for c in m if c not in m.rectificaciones and (m[c] or any(n < 0 and not rectificada(x) for x, n in m.lineas[c])))
    m["total"] = m.suma(*m.operadores)
    m["vendido"] = m.suma(*(c for c in m.operadores if c[0] in "ES"))
    return m


def hay_que_presentar(m):
    return bool(m.operadores or m.rectificaciones or m.sin_saber)


def periodo_escrito(año, periodo):
    """«1T» de 2026 → «el 1.er trimestre de 2026»; «04» → «abril de 2026»."""
    from .trimestre import nombre_periodo

    return f"el {periodo[0]}.{'er' if periodo[0] in '13' else 'º'} trimestre de {año}" if periodo.endswith("T") else f"{nombre_periodo(periodo)} de {año}"


def periodos(t, ingresos, gastos, anteriores=()):
    """Las declaraciones del trimestre: [(periodo, meses, marca)], con periodo «1T» o «04», los meses que entran y la marca «X» de la
    posición 186. `anteriores`: lo vendido (E y S) en los cuatro trimestres anteriores."""
    meses = (3 * t - 2, 3 * t - 1, 3 * t)
    if any(v > LIMITE for v in anteriores):
        return [(f"{m:02d}", (m,), "") for m in meses]
    vendido, sale = 0.0, []
    for i, m in enumerate(meses):
        vendido = round(vendido + modelo_349(t, ingresos, gastos, (m,))["vendido"], 2)
        if vendido > LIMITE:
            if i == 0:
                sale.append((f"{m:02d}", (m,), ""))
            elif i == 1:
                sale.append((f"{m:02d}", meses[:2], "X"))
            else:
                return [(f"{t}T", meses, "")]
            return sale + [(f"{x:02d}", (x,), "") for x in meses[i + 1:]]
    return [(f"{t}T", meses, "")]


def titulos(m):
    from .libros import _eur

    return (
        *((c, f"{CLAVES[c[0]]}: {m.nombres[c] or 'sin nombre'} ({c[2:]})") for c in m.operadores),
        *((c, f"Rectifica {periodo_escrito(r['año'], r['periodo'])}. {CLAVES[c[0]]}: {m.nombres[r['quien']] or 'sin nombre'} ({r['quien'][2:]}). Se declaró "
              f"{_eur(r['antes'])} y queda en") for c, r in m.rectificaciones.items()),
        ("total", "Total de las operaciones"),
    )


def errores_349(declarante, m, anteriores=()):
    """Lo que impide hacer el fichero. `anteriores`: lo vendido (E y S) en los cuatro trimestres anteriores."""
    mal = []
    sin = [m.nombres[c] or c[2:] for c in dict.fromkeys([*m.operadores, *(r["quien"] for r in m.rectificaciones.values())]) if not nif_ue(c[2:])]
    if sin:
        mal.append(
            "Falta el NIF de la UE (con las dos letras del país) de: "
            + ", ".join(sin)
            + "."
        )
    # una factura en negativo solo se resta de lo del periodo si rectifica algo de este mismo periodo: si no se sabe qué rectifica (o no
    # consta lo que se declaró entonces), sin fichero y a mano
    no_se_sabe = {}
    for c, x in [(c, x) for c in m.operadores for x, n in m.lineas[c] if n < 0 and not rectificada(x)] + m.sin_saber:
        no_se_sabe.setdefault(m.nombres[c] or c[2:], set()).add(x.get("numero") or "sin número")
    for nombre, numeros in no_se_sabe.items():
        mal.append(
            f"Con {nombre} hay facturas que rectifican otras ({', '.join(sorted(numeros))}) y no consta aquí la que rectifican o lo que se declaró de ella: "
            "si es de un periodo ya declarado, no se resta de este, va como rectificación de aquel. Hay que presentarlo a mano en el formulario de Hacienda."
        )
    negativos = [m.nombres[c] or c[2:] for c in m.operadores if m[c] < 0 and (m.nombres[c] or c[2:]) not in no_se_sabe]
    negativos += [m.nombres[r["quien"]] or r["quien"][2:] for c, r in m.rectificaciones.items() if m[c] < 0]
    if negativos:
        mal.append(f"Con {', '.join(negativos)} sale una base en negativo, que el 349 no admite: las rectificativas quitan más de lo que se declaró. Revísalas.")
    if not declarante.get("nombre", "").strip():
        mal.append(
            "Falta el nombre del declarante tal como lo tiene Hacienda (en una persona: apellidos y nombre)."
        )
    if not nueve_cifras(declarante.get("telefono")):
        mal.append(
            "Falta un teléfono de contacto de 9 cifras (en «Año», en «Quién declara»)."
        )
    if not declarante.get("contacto", "").strip():
        mal.append("Falta la persona de contacto (en «Año», en «Quién declara»).")
    return mal


def _importe(n, largo):
    return f"{round(abs(n) * 100):0{largo}d}"


def numero_349(año, periodo, orden=1):
    """El que lleva su fichero: 13 cifras, y empieza por 349."""
    return f"349{año}{periodo[0]}{orden:05d}" if periodo.endswith("T") else f"349{año}{periodo}{orden:04d}"


def solo_con(lineas, meses):
    """La declaración que lleva solo esas líneas, [(quién, línea)]."""
    m = Modelo()
    m.nombres, m.meses, m.rectificaciones, m.sin_saber = {}, tuple(meses), {}, []
    for quien, x in lineas:
        m.nombres.setdefault(quien, x.get("nombre") or "")
        m.sumar(quien, x, x["base"])
    m.operadores = sorted(m)
    m["total"] = m.suma(*m.operadores)
    return m


def fichero_349(año, t, declarante, m, periodo=None, marca="", anterior="", orden=1):
    """Bytes del fichero para la sede de Hacienda. `declarante`: {nif, nombre, telefono, contacto}. `periodo`: «01» a «12» si es
    mensual (si no, el trimestre `t`); `marca`: «X» si es la del segundo mes con el primero (posición 186). `anterior`: el número de la que ya se presentó,
    si esta es una complementaria («C» en la posición 121, y aquel en la 123); `orden`: para el suyo, que tiene que ser otro."""
    periodo = periodo or f"{t}T"
    numero = numero_349(año, periodo, orden)
    nif = declarante["nif"].rjust(9, "0")
    cab = (
        f"1349{año}"
        + nif
        + nombre_oficial(declarante["nombre"], declarante["nif"])
        + " "
        + nueve_cifras(declarante["telefono"])
        + _letras(declarante["contacto"].replace(",", " "), 40)
        + numero
        + ("C " if anterior else "  ")
        + (anterior or "0" * 13)
        + periodo
        + f"{len(m.operadores):09d}"
        + _importe(m["total"], 15)
        + f"{len(m.rectificaciones):09d}"
        + _importe(m.suma(*m.rectificaciones), 15)
        + (marca or " ")
    ).ljust(500)
    filas = [cab]

    def operador(c):  # hasta la clave (posición 133), igual en los dos registros
        pais, numero = nif_ue(c[2:])
        return f"2349{año}" + nif + " " * 58 + pais + numero.ljust(15) + _letras(m.nombres[c], 40) + c[0]

    filas += [(operador(c) + _importe(m[c], 13)).ljust(500) for c in m.operadores]
    for c, r in m.rectificaciones.items():
        filas.append((operador(r["quien"]) + " " * 13 + f"{r['año']}{r['periodo']}" + _importe(m[c], 13) + _importe(r["antes"], 13)).ljust(500))
    assert all(len(f) == 500 for f in filas)
    return "".join(filas).encode("latin-1")
