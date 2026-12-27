"""Los honorarios del despacho: lo que cobra a cada cliente, facturado desde su propia carpeta (con VERI*FACTU, como cualquier factura
emitida), y lo que falta por cobrar.

- En `despacho.json`, apartado «honorarios»: la carpeta del propio despacho («propia», la que emite) y, por cliente, el concepto, el
  importe sin IVA, cada cuánto (mensual, trimestral o anual), desde qué periodo, el IVA, la retención de IRPF si el despacho es un
  profesional persona física y el cliente una empresa o profesional (15 %; 7 % los tres primeros años) y el domicilio del cliente (si
  no se escribe, el que tiene puesto el cliente para emitir).
- Cada periodo empezado y sin facturar sale «por facturar»; una persona las revisa y las emite (de una en una o todas). La factura de
  un periodo ya acabado lleva como fecha de la operación su último día.
- Cobros: los que se marcan a mano con su fecha y los de las remesas que abona el banco (en `despacho.json`), y los que entran en el banco del
  despacho: la entrada que nombra la factura y es de su importe pasa sola, y la que solo nombra al cliente se propone (`cobros.casar`). Eso se guarda
  solo en el banco: aquí se lee de allí (`_del_banco`). Lo que pasa de 30 días sin cobrar sale en el tablero del despacho.
- Al cambiar el importe de una cuota se dice desde qué mes; lo de antes, en «antes», sigue a su precio.
- Un recibo devuelto se marca aquí o, con el cargo del banco delante, en «Banco» (`Banco.recibo`): su factura vuelve a estar sin cobrar.

Nada se emite solo: emitir es de una persona, en la pantalla de la carpeta del despacho o con la orden `despacho honorarios emitir`."""

import calendar
import re
from datetime import date, timedelta
from pathlib import Path

from . import a_la_vez, privado
from .bandeja import quieta
from .comprobar import fecha_escrita, fecha_iso
from .despacho import en_turno
from .importes import cantidad, centimos, seguidos, solo_codigo_nif
from .importes import eur as _eur
from .a_la_vez import corta, sigue_igual

PERIODOS = {"mensual": "Mensual", "trimestral": "Trimestral", "anual": "Anual"}
MESES = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)
CAMPOS = (
    "concepto",
    "importe",
    "periodo",
    "desde",
    "iva",
    "retencion",
    "direccion",
    "baja",
    "iban",  # domiciliación: la cuenta del cliente, la referencia del mandato SEPA que firmó y su fecha
    "mandato",
    "mandato_fecha",
)
DE_COBRO = ("direccion", "iban", "mandato", "mandato_fecha")  # se quedan aunque se quite la cuota: hacen falta para cobrar lo ya facturado
AL = {"mensual": "al mes", "trimestral": "al trimestre", "anual": "al año"}
VENCIDA = 30  # días sin cobrar para avisar
DEVOLUCION = 425  # días tras el cargo en que se puede devolver un recibo: 8 semanas, o 13 meses si no estaba autorizado (arts. 49.1 y 43.1 del RDL 19/2018)


class NoSe(ValueError):
    """Lo que no se puede hacer, dicho para una persona."""


def _periodo(fecha, cada):
    """La clave del periodo de esa fecha: «2026-03», «2026-1T» o «2026»."""
    if cada == "mensual":
        return f"{fecha.year}-{fecha.month:02d}"
    if cada == "trimestral":
        return f"{fecha.year}-{(fecha.month - 1) // 3 + 1}T"
    return str(fecha.year)


def _limites(clave):
    """(primer día, último día) de un periodo."""
    if m := re.fullmatch(r"(\d{4})-(\d{2})", clave):
        a, mes = int(m[1]), int(m[2])
        return date(a, mes, 1), date(a, mes, calendar.monthrange(a, mes)[1])
    if m := re.fullmatch(r"(\d{4})-([1-4])T", clave):
        a, t = int(m[1]), int(m[2])
        return date(a, 3 * t - 2, 1), date(a, 3 * t, calendar.monthrange(a, 3 * t)[1])
    a = int(clave)
    return date(a, 1, 1), date(a, 12, 31)


def nombre_periodo(clave):
    """«enero de 2026», «1.er trimestre de 2026», «2026»."""
    if m := re.fullmatch(r"(\d{4})-(\d{2})", clave):
        return f"{MESES[int(m[2]) - 1]} de {m[1]}"
    if m := re.fullmatch(r"(\d{4})-([1-4])T", clave):
        return f"{m[2]}.{'er' if m[2] in '13' else 'º'} trimestre de {m[1]}"
    return f"año {clave}"


def _mandato_mal(referencia, firmado, hoy):
    """Por qué no vale el mandato SEPA de un cliente domiciliado, o None. La referencia tiene que salir en la remesa tal como está en el
    mandato que firmó (el banco la casa con él): si lleva algo que SEPA no admite o pasa de 35, no se cambia ni se corta; se dice."""
    if not re.fullmatch(r"[A-Za-z0-9+?/:().,' -]{1,35}", referencia):
        return "la referencia del mandato SEPA tiene hasta 35 letras sin tildes, cifras, espacios o estos signos: + ? / - : ( ) . , '"
    if firmado > hoy:
        return "la fecha del mandato SEPA es el día en que lo firmó el cliente: no puede ser posterior a hoy"
    if firmado.year < 2000:  # «0026-01-10» llegaba así al banco
        return "la fecha del mandato SEPA es el día en que lo firmó el cliente: mira el año"
    return None


def _dia(texto, que, hoy=None):
    """El día de un cobro o de un abono como lo escribe una persona («2026-02-05», «05/02/2026»): uno que existe y ya ha llegado."""
    dia = fecha_iso(texto)
    if not dia or dia < "2000":  # «0002-12-05»: el año, a medio escribir
        raise NoSe(f"La fecha {que} no se entiende: escríbela como 05/02/2026.")
    if dia > (hoy or date.today()).isoformat():
        raise NoSe(f"La fecha {que} no puede ser posterior a hoy.")
    return dia


def _siguiente(clave, cada):
    inicio, fin = _limites(clave)
    return _periodo(date.fromordinal(fin.toordinal() + 1), cada)


def _mes(texto):
    """«2026-10» de un mes como lo escribe una persona («10/2026», «2026-10», «01/10/2026»); vacío si no se entiende."""
    t = str(texto or "").strip()
    m = re.fullmatch(r"(?P<mes>\d{1,2})[-/.](?P<a>\d{4})|(?P<a2>\d{4})[-/.](?P<mes2>\d{1,2})", t)
    if not m:
        return fecha_iso(t)[:7]
    a, mes = m["a"] or m["a2"], int(m["mes"] or m["mes2"])
    return f"{a}-{mes:02d}" if 1 <= mes <= 12 else ""


def _se_pisan(a, b):
    """Si dos periodos tienen días en común (marzo y el primer trimestre)."""
    return _limites(a)[0] <= _limites(b)[1] and _limites(b)[0] <= _limites(a)[1]


def _periodos(x, hoy):
    """[(periodo, importe sin IVA)] de una cuota (`Honorarios.leer`) que ya han empezado, cada uno al precio que tenía entonces."""
    sale = []
    for t in x["tramos"]:
        k = _periodo(max(t["desde"], date(2000, 1, 1)), t["periodo"])  # guardado con el año mal («0026-01») antes de que se mirase
        while _limites(k)[0] <= min(hoy, t["hasta"] or hoy) and (not x["baja"] or _limites(k)[0] <= x["baja"]):
            sale.append((k, t["importe"]))
            k = _siguiente(k, t["periodo"])
    return sale


def _desde_cuando(antes, nueva, ya, hoy):
    """Los días en que puede empezar a valer una cuota nueva (`Honorarios.leer`), del más viejo al más nuevo: el principio de cada periodo de los que no hay
    nada facturado de ahí en adelante (`ya`), los que ya han empezado y los de un año más. A mitad de un periodo de los de antes no: se cobraría dos veces; salvo
    desde el principio, si no hay nada facturado, que entonces no queda ninguno de antes."""
    empieza = max(antes["desde"], date(2000, 1, 1))
    primero = max([_limites(_periodo(empieza, antes["tramos"][0]["periodo"]))[0], *(_limites(p)[1] + timedelta(days=1) for p in ya)])
    sale, k = [] if ya else [_limites(_periodo(empieza, nueva["periodo"]))[0]], _periodo(primero, nueva["periodo"])
    while not sale or sale[-1] <= hoy or _limites(k)[0] <= hoy + timedelta(days=366):
        dia = _limites(k)[0]
        de_antes = next(t["periodo"] for t in antes["tramos"] if not t["hasta"] or dia <= t["hasta"])
        if dia >= primero and dia not in sale and (ya or dia > sale[0]) and _limites(_periodo(dia, de_antes))[0] == dia:
            sale.append(dia)
        k = _siguiente(k, nueva["periodo"])
    return sale


def del_despacho(b):
    """Los `Honorarios` del despacho si esta es su carpeta (la que los factura); si no, o si su fichero no se puede leer, None. Lo pregunta el banco (`cobros.facturas`,
    `Banco.recibo`): qué se ha cobrado ya y qué recibos van en las remesas no está en la carpeta, sino en el despacho."""
    from .despacho import Despacho

    try:
        h = Honorarios(Despacho(b.despacho))
        return h if h.es_propia(b.carpeta) else None
    except Exception:  # noqa: BLE001 (sin despacho, o con su lista rota: lo dice la puerta)
        return None


class Honorarios:
    def __init__(self, despacho):
        self.d = despacho
        self._mirando = None  # la carpeta del despacho mientras dura `ver`: siempre la misma, para hacer una sola vez las cuentas de su banco

    # --- lo escrito ---
    def _todo(self):
        h = self.d._leer().get("honorarios") or {}
        return {
            "propia": h.get("propia", ""),
            "clientes": h.get("clientes", {}),
            "emitidas": h.get("emitidas", {}),
            "cobros": h.get("cobros", {}),
            "acreedor": h.get("acreedor", {}),  # la cuenta del despacho para las remesas: iban, bic, sufijo
            "remesas": h.get("remesas", []),
            "anuladas": h.get("anuladas", []),  # las remesas que no se llegaron a mandar al banco
            "otras": h.get("otras", {}),  # {carpeta del despacho de antes: {emitidas, cobros, remesas, de_verdad}} (`_cambiar_de_carpeta`)
        }

    def _guardar(self, h):
        todo = self.d._leer()
        todo["honorarios"] = h
        self.d._escribir(todo)

    def propia(self):
        """La Bandeja de la carpeta del despacho, o None si no está puesta."""
        from .bandeja import Bandeja

        if self._mirando is not None:
            return self._mirando
        p = self._todo()["propia"]
        if not (p and (Path(p) / ".facturas").is_dir()):
            return None
        b = Bandeja(p)
        b.despacho = self.d.fichero
        return b

    def es_propia(self, carpeta):
        p = self._todo()["propia"]
        return bool(p) and str(self.d.como_consta(Path(carpeta).expanduser().resolve())) == p

    @en_turno
    def poner_propia(self, carpeta):
        carpeta = self.d.como_consta(Path(carpeta).expanduser().resolve())
        if not (carpeta / ".facturas").is_dir():
            raise NoSe(
                f"La carpeta {carpeta} no tiene datos del programa: ábrela antes una vez con el nombre y el NIF del despacho."
            )
        if any(
            c["carpeta"] == str(carpeta) for c in self.d._leer()["clientes"].values()
        ):
            raise NoSe(
                "Esa carpeta es de un cliente: la del despacho tiene que ser otra."
            )
        h = self._todo()
        if (vieja := h["propia"]) and vieja != str(carpeta):
            self._cambiar_de_carpeta(h, str(carpeta))
            self.d.apartar(vieja)
        h["propia"] = str(carpeta)
        self._guardar(h)

    def _cambiar_de_carpeta(self, h, nueva):
        """Lo apuntado (facturas, cobros y remesas) va por el número de la factura, y la F2026-00001 de otra carpeta es otra factura. Al pasar
        de la carpeta de pruebas a la de verdad (en la de pruebas no se puede), la nueva salía cobrada porque lo estaba la de pruebas, y
        los meses facturados en pruebas no se facturaban nunca. Se queda guardado con su carpeta, por si se vuelve a ella; salvo que la
        nueva sea la misma, movida o copiada: tiene las mismas facturas. Lo facturado de verdad en la otra no se vuelve a facturar."""
        from .bandeja import Bandeja
        from .emitir import Emision

        def registradas(carpeta):
            """({número: huella de su registro, que no es igual en dos facturas distintas con el mismo número}, si emite de verdad)."""
            b = Bandeja(carpeta)
            entorno = Emision(b).ajustes["entorno"]
            with b._db() as db:
                return {r["numserie"]: r["huella"] for r in db.execute("SELECT numserie, huella FROM registros WHERE clase = 'alta'")}, entorno == "produccion"

        vieja, (ahora, _) = h["propia"], registradas(nueva)
        try:
            if not (Path(vieja) / ".facturas").is_dir():
                raise ValueError("ya no está")
            antes, de_verdad = registradas(vieja)
        except Exception:  # noqa: BLE001 (movida, borrada o rota: la nueva es la misma si tiene todos sus números; si no, cuenta lo facturado)
            antes, de_verdad = ahora, True
        numeros = {n for periodos in h["emitidas"].values() for n in periodos.values()} | {*h["cobros"]} | {n for r in h["remesas"] for n in r["adeudos"]}
        if nueva not in h["otras"] and all(n in ahora and ahora[n] == antes.get(n) for n in numeros):
            return
        h["otras"][vieja] = {k: h[k] for k in ("emitidas", "cobros", "remesas")} | {"de_verdad": de_verdad}
        h |= {"emitidas": {}, "cobros": {}, "remesas": []} | {k: v for k, v in h["otras"].pop(nueva, {}).items() if k != "de_verdad"}

    @staticmethod
    def _de_otras(h):
        """{clave: {periodo: numserie}} de lo que se facturó de verdad (no en pruebas) desde otra carpeta del despacho."""
        sale = {}
        for o in h["otras"].values():
            for clave, periodos in o["emitidas"].items() if o["de_verdad"] else ():
                sale.setdefault(clave, {}).update(periodos)
        return sale

    def tiene(self, clave, h=None):
        """Si hay una cuota o facturas apuntadas con esa clave, aunque el cliente ya no esté en la lista. `h`: lo de `_todo`, si ya se ha leído."""
        h = h or self._todo()
        return bool(h["clientes"].get(clave) or h["emitidas"].get(clave) or self._de_otras(h).get(clave))

    def de_otro(self, clave, nif):
        """De quién son los honorarios que hay con esa clave, si no son de quien tiene ese NIF (el de sus facturas); None si se puede usar."""
        from .emitir import Emision

        if not self.tiene(clave):
            return None
        h, b = self._todo(), self.propia()
        suyas = set(self._hechas(h).get(clave, {}).values())
        clientes = [f["destinatario"] for f in (Emision(b).todas() if b else []) if f["numserie"] in suyas]
        if nif and any(solo_codigo_nif(x["nif"]) == nif for x in clientes):
            return None
        return clientes[0]["nombre"] if clientes else "un cliente"

    def _como_queda(self, h, clave, crudo, hoy, importe_desde=""):
        """Lo que se guardaría de un cliente con lo que se ha escrito. Sin importe ya no tiene cuota, y queda cómo se le cobra (`DE_COBRO`). `importe_desde`: el mes en
        que empieza el importe nuevo (uno de los de `_desde_cuando`); lo de antes pasa a «antes», [{hasta, importe, periodo}]. Sin él, vale para todo."""
        viejo = h["clientes"].get(clave) or {}
        datos = {
            c: str(crudo.get(c, "")).strip()[:200]
            for c in CAMPOS
            if str(crudo.get(c, "")).strip()
        }
        datos |= {c: _mes(datos[c]) or datos[c] for c in ("desde", "baja") if c in datos}
        if not datos.get("importe"):
            if not viejo.get("importe") and datos.keys() - {*DE_COBRO, "periodo"}:
                raise NoSe("Falta el importe de los honorarios, sin IVA.")
            return {c: (datos or viejo)[c] for c in DE_COBRO if (datos or viejo).get(c)}
        if not viejo.get("importe"):
            return datos
        antes, nueva = self.leer(viejo), self.leer(datos)
        if (antes["importe"], antes["periodo"]) == (nueva["importe"], nueva["periodo"]):
            return datos | ({"antes": viejo["antes"]} if viejo.get("antes") else {})
        if importe_desde:
            dia = date.fromisoformat((_mes(importe_desde) or "0001-01") + "-01")
            if dia not in _desde_cuando(antes, nueva, self._facturado(h, clave), hoy):
                raise NoSe("El importe nuevo no puede empezar ese mes: tiene que ser el principio de un periodo que esté sin facturar, y todos los de después.")
            hasta = f"{dia - timedelta(days=1):%Y-%m}"
            datos["antes"] = [{"hasta": min(hasta, t["hasta"].strftime("%Y-%m") if t["hasta"] else hasta), "importe": t["escrito"], "periodo": t["periodo"]}
                              for t in antes["tramos"] if t["desde"] < dia]
            if datos["antes"]:  # lo de antes, desde cuando era
                datos["desde"] = min(viejo["desde"], datos["desde"])
        return {k: v for k, v in datos.items() if v}

    def _facturado(self, h, clave):
        """{periodo: numserie} de lo que ya se le ha facturado, también de verdad desde otra carpeta del despacho."""
        return self._de_otras(h).get(clave, {}) | self._hechas(h).get(clave, {})

    def _sigue(self, h, clave, visto):
        """Que lo de ese cliente siga como lo enseñaba la página que lo manda (`visto`, su «marca»): va la línea entera, también la cuenta y el mandato (`a_la_vez.Otra`)."""
        if visto not in (None, marca := corta(h["clientes"].get(clave) or {})):
            sigue_igual(visto, marca, f"Lo de «{next((c['nombre'] for c in self.d.clientes() if c['clave'] == clave), '') or clave}»")

    def pregunta(self, clave, crudo, hoy=None, importe_desde="", seguro=False, visto=None):
        """Lo que hay que preguntar antes de guardar unos honorarios (`poner`), o None: desde qué mes vale un importe distinto («opciones», y «defecto»: el primero sin
        facturar que no ha empezado), o si de verdad se quita la cuota o deja de salir algo que estaba por facturar (con `seguro` ya se ha dicho que sí)."""
        hoy, h = hoy or date.today(), self._todo()
        self._sigue(h, clave, visto)
        viejo = h["clientes"].get(clave) or {}
        if clave not in self.d._leer()["clientes"] or not viejo.get("importe"):
            return None
        antes, quedan = self.leer(viejo), [x for x in self.por_facturar(hoy) if x["clave"] == clave]
        datos = self._como_queda(h, clave, crudo, hoy, importe_desde)
        nueva = self.leer(datos)
        if datos.get("importe") and not importe_desde and (antes["importe"], antes["periodo"]) != (nueva["importe"], nueva["periodo"]):
            ya = self._facturado(h, clave)
            if ya or antes["desde"] <= hoy:  # la que aún no ha empezado no tiene nada de antes
                dias = _desde_cuando(antes, nueva, ya, hoy)
                defecto = next(d for d in dias if d > hoy)
                if nueva["desde"] > antes["desde"] and nueva["desde"] in dias:  # lo ha dicho ya, en «Desde»
                    defecto = nueva["desde"]
                return {"texto": f"¿Desde cuándo se cobran {_eur(nueva['importe'])} {AL[nueva['periodo']]}? Lo de antes sigue a {_eur(antes['importe'])} {AL[antes['periodo']]}.",
                        "opciones": [{"valor": f"{d:%Y-%m}", "texto": nombre_periodo(_periodo(d, nueva["periodo"]))} for d in dias], "defecto": f"{defecto:%Y-%m}",
                        "boton": "Guardar"}
        if seguro:
            return None
        salen = [k for k, _ in _periodos(nueva, hoy)]
        fuera = [x for x in quedan if not any(_se_pisan(x["periodo"], k) for k in salen)]
        cuales = f"{seguidos([x['texto'] for x in fuera])} ({_eur(sum(x['a_pagar'] for x in fuera))})" if fuera else ""
        if not datos.get("importe"):
            return {"texto": "Sin importe no se le cobra nada más." + (f" Estaba por facturar, y dejará de salir: {cuales}." if fuera else "") + " Su cuenta y su mandato se guardan.",
                    "boton": "Quitar la cuota"}
        return {"texto": f"Con este cambio deja de salir por facturar: {cuales}. Si hay que cobrarlo, factúralo antes.", "boton": "Guardar igual"} if fuera else None

    def escrito(self, clave):
        """Los honorarios de ese cliente como se escribieron; vacío si no tiene."""
        return self._todo()["clientes"].get(clave) or {}

    @en_turno
    def poner(self, clave, crudo, hoy=None, importe_desde="", visto=None):
        """Los honorarios de un cliente (todo como texto, como lo escribe una persona; `_como_queda`). Con `crudo` vacío se quita la cuota. `visto`: `_sigue`."""
        lista = self.d._leer()["clientes"]
        if clave not in lista:
            raise KeyError(clave)
        h = self._todo()
        self._sigue(h, clave, visto)
        datos = self._como_queda(h, clave, crudo, hoy or date.today(), importe_desde)
        if not datos:
            h["clientes"].pop(clave, None)
        else:
            x = self.leer(datos)  # que se entienda antes de guardarlo
            if x["desde"] and x["desde"].year < 2000:
                raise NoSe("«Desde» es el mes desde el que se le cobran los honorarios, como 01/2026: mira el año.")
            if x["iban"] and (mal := _mandato_mal(x["mandato"], x["mandato_fecha"], hoy or date.today())):
                raise NoSe(mal[0].upper() + mal[1:] + ".")
            if x["iban"] and (otro := next((k for k, c in h["clientes"].items() if k != clave and k in lista and c.get("iban") and c.get("mandato") == x["mandato"]), None)):
                raise NoSe(f"La referencia del mandato «{x['mandato']}» ya es la de «{otro}»: cada mandato SEPA lleva la suya.")
            h["clientes"][clave] = datos
        self._guardar(h)

    @staticmethod
    def leer(x):
        """Lo escrito de un cliente, con números. NoSe si algo no se entiende. Quien ya no tiene cuota no lleva importe, ni desde cuándo, ni «tramos»: lo que se
        cobraba en cada época, [{desde, hasta (None en la de ahora), importe, periodo, escrito}]."""
        con_cuota = bool(str(x.get("importe", "")).strip() or x.get("desde"))
        importe = cantidad(x.get("importe", ""))
        if con_cuota and (importe is None or importe <= 0):
            raise NoSe(
                "El importe de los honorarios (sin IVA) tiene que ser un número mayor que cero."
            )
        cada = x.get("periodo") or "mensual"
        if cada not in PERIODOS:
            raise NoSe("Los honorarios son mensuales, trimestrales o anuales.")
        iva = cantidad(x.get("iva") or "21")
        if iva not in (0, 4, 10, 21):
            raise NoSe("El IVA de los honorarios es 21 (o 0, 4 o 10).")
        retencion = cantidad(x.get("retencion") or "0")
        if retencion is None or not 0 <= retencion <= 47:
            raise NoSe("La retención de IRPF va de 0 a 47 %.")
        for c, dicho in (("desde", "Desde"), ("baja", "Hasta")):
            if x.get(c) and not _mes(x[c]):
                raise NoSe(f"«{dicho}» no se entiende: escribe el mes y el año, como 10/2026.")
        if con_cuota and not x.get("desde"):
            raise NoSe("Falta desde qué mes se cobran los honorarios (como 10/2026).")
        desde, baja = (date.fromisoformat(_mes(x[c]) + "-01") if x.get(c) else None for c in ("desde", "baja"))
        tramos, empieza = [], desde
        for t in (x.get("antes") or ()) if con_cuota else ():
            acaba = _limites(t["hasta"])[1]
            if acaba >= empieza:
                tramos.append({"desde": empieza, "hasta": acaba, "importe": cantidad(t["importe"]), "periodo": t["periodo"], "escrito": t["importe"]})
                empieza = acaba + timedelta(days=1)
        if con_cuota:
            tramos.append({"desde": empieza, "hasta": None, "importe": importe, "periodo": cada, "escrito": str(x["importe"]).strip()})
        from .ficheros_aeat import iban_valido

        iban = re.sub(r"\s", "", x.get("iban", "")).upper()
        if iban and not iban_valido(iban):
            raise NoSe("El IBAN del cliente no es válido.")
        mandato_fecha = None
        if x.get("mandato_fecha"):
            try:
                mandato_fecha = date.fromisoformat(fecha_iso(x["mandato_fecha"]) or x["mandato_fecha"])
            except ValueError:
                raise NoSe("La fecha del mandato no se entiende: escríbela como 15/01/2026.") from None
        if iban and not (x.get("mandato") and mandato_fecha):
            raise NoSe("Para domiciliar hacen falta la referencia del mandato SEPA que firmó el cliente y su fecha.")
        return {
            "concepto": x.get("concepto") or "Honorarios de asesoría",
            "importe": importe,
            "periodo": cada,
            "desde": desde,
            "tramos": tramos,
            "iva": int(iva),
            "retencion": retencion,
            "direccion": x.get("direccion", ""),
            "baja": baja,
            "iban": iban,
            "mandato": x.get("mandato", ""),
            "mandato_fecha": mandato_fecha,
        }

    # --- lo que toca facturar ---
    def _hechas(self, h):
        """{clave: {periodo: numserie}} de lo ya facturado. Lo dice la propia factura, que lleva de qué cliente y periodo salió
        (`Emision.emitir(origen=)`); de las de antes, que no lo llevan, lo apuntado en el despacho. Una factura anulada no cuenta: su
        periodo vuelve a salir por facturar."""
        from .emitir import Emision

        b = self.propia()
        if b is None:
            return h["emitidas"]
        e = Emision(b)
        anuladas = {f["numserie"] for f in e.todas() if f["anulada"]}
        ya = {clave: {k: n for k, n in periodos.items() if n not in anuladas} for clave, periodos in h["emitidas"].items()}
        for o, n in e.origenes():
            if "honorarios" in o:
                ya.setdefault(o["honorarios"], {})[o["periodo"]] = n
        return ya

    def por_facturar(self, hoy=None):
        """[{clave, nombre, nif, periodo, texto, base, total, a_pagar, datos (para emitir), falta}]: cada periodo ya empezado y sin factura. La
        primera de cada cliente lleva los suplidos y las provisiones que tenga pendientes (`fondos`): «suplidos» y «provision», cuánto. «recibo»: la remesa
        en la que va el de la factura que se anuló de ese periodo (`_de_anuladas`)."""
        from . import fondos
        from .emitir import Emision

        hoy = hoy or date.today()
        h, sale = self._todo(), []
        propia = self.propia()
        por_cobrar = {x["nif"] for x in fondos.pendiente(propia)} if propia else set()
        hechas, otras = self._hechas(h), self._de_otras(h)
        recibos = self._de_anuladas(h, Emision(propia).todas()) if propia and h["remesas"] else {}
        nombres = {c["clave"]: c for c in self.d.clientes()}
        for clave, crudo in sorted(h["clientes"].items()):
            c = nombres.get(clave)
            if not c:
                continue
            x = self.leer(crudo)
            ya = otras.get(clave, {}) | hechas.get(clave, {})
            for k, importe in _periodos(x, hoy):
                if k not in ya:
                    direccion = x["direccion"]
                    falta = []
                    # al cambiar cada cuánto se cobra (de mensual a trimestral), el periodo nuevo puede pisar meses ya facturados
                    if pisa := sorted(p for p in ya if _se_pisan(p, k)):
                        falta.append("cambiar «Desde»: parte de este periodo ya está facturada (" + ", ".join(map(nombre_periodo, pisa)) + ")")
                    if not direccion and c["existe"]:
                        try:
                            direccion = Emision(self.d.bandeja(clave)).ajustes.get(
                                "direccion", ""
                            )
                        except Exception:  # noqa: BLE001 (sin datos de emitir: se escribe a mano)
                            direccion = ""
                    if not direccion:
                        falta.append("el domicilio del cliente")
                    if not c["nif"] or not c["nombre"]:
                        falta.append(
                            "el nombre y el NIF del cliente (se leen de su carpeta)"
                        )
                    fin = _limites(k)[1]
                    base = round(importe, 2)
                    cuota = centimos(base * x["iva"] / 100)  # como al emitirla (`Emision._cuentas`)
                    retenido = centimos(base * x["retencion"] / 100)
                    linea = {
                        "concepto": f"{x['concepto']}, {nombre_periodo(k)}",
                        "precio": base,
                        "tipo": x["iva"],
                        **({"causa": "E1"} if not x["iva"] else {}),
                    }
                    datos = {
                        "tipo": "F1",
                        "cliente": {
                            "nombre": c["nombre"],
                            "nif": c["nif"],
                            "direccion": direccion,
                            "pais": "ES",
                        },
                        "lineas": [linea],
                        **({"retencion": x["retencion"]} if x["retencion"] else {}),
                        **({"fecha_operacion": fin.isoformat()} if fin < hoy else {}),
                    }
                    a_pagar, de_mas = round(base + cuota - retenido, 2), {}
                    if c["nif"] in por_cobrar:
                        por_cobrar.discard(c["nif"])
                        datos["fondos"] = "todos"
                        with propia._db() as db:
                            suplidos, provision = fondos.sumas({"fondos": fondos.para_factura(db, "todos", c["nif"], a_pagar)})
                        a_pagar, de_mas = round(a_pagar + suplidos - provision, 2), {"suplidos": suplidos, "provision": provision}
                    sale.append(
                        {
                            "clave": clave,
                            "nombre": c["nombre"],
                            "nif": c["nif"],
                            "periodo": k,
                            "texto": nombre_periodo(k),
                            "base": base,
                            "total": round(base + cuota, 2),
                            "a_pagar": a_pagar,
                            "datos": datos,
                            "falta": falta,
                            **de_mas,
                            **({"recibo": recibos[clave, k]} if (clave, k) in recibos else {}),
                            "marca": corta([base, a_pagar, falta]),
                        }
                    )
        return sale

    def lo_que_queda(self, hoy=None):
        """{clave: lo que hay sin facturar y sin cobrar de ese cliente}, dicho para quien lo va a quitar de la lista del despacho. De quien no deja nada, nada."""
        por_facturar, deben = {}, {}
        for x in self.por_facturar(hoy):
            por_facturar.setdefault(x["clave"], []).append(x)
        for x in reversed(self.emitidas(hoy)):
            if x["queda"] > 0:
                deben.setdefault(x["clave"], []).append(x)
        sale = {k: f"Queda por facturar: {seguidos([x['texto'] for x in xs])} ({_eur(sum(x['a_pagar'] for x in xs))}). Fuera de la lista ya no saldrá: si hay que cobrarlo, factúralo antes."
                for k, xs in por_facturar.items()}
        for k, xs in deben.items():
            sale[k] = (sale[k] + " " if k in sale else "") + f"Queda por cobrar: {seguidos([x['numserie'] for x in xs])} ({_eur(sum(x['queda'] for x in xs))}). Eso se sigue viendo en «Honorarios»."
        return sale

    def emitir(self, cuales, hoy=None, quien="persona", vistas=None):
        """Emite las de `cuales` [(clave, periodo)] desde la carpeta del despacho. Devuelve [(clave, periodo, numserie o error)]. `vistas`: la «marca» de cada una en la página, por su
        orden; con una sola que ya no sea del mismo importe no se emite ninguna (`a_la_vez.Otra`)."""
        from .emitir import Emision, NoSePuede

        b = self.propia()
        if b is None:
            raise NoSe(
                "Falta la carpeta del despacho, desde la que se emiten sus facturas (`despacho honorarios propia <carpeta>`)."
            )
        e = Emision(b)
        pendientes = {(x["clave"], x["periodo"]): x for x in self.por_facturar(hoy)}
        for cual, visto in zip(cuales, vistas or ()):
            if x := pendientes.get(cual):
                sigue_igual(visto, x["marca"], f"Lo de {x['nombre'] or x['clave']} de {x['texto']}")
        sale = []
        for clave, periodo in cuales:
            x = pendientes.pop((clave, periodo), None)  # una vez cada uno, aunque venga repetido
            if not x:
                sale.append(
                    (
                        clave,
                        periodo,
                        "no está por facturar (ya emitida o fuera de plazo)",
                    )
                )
                continue
            if x["falta"]:
                sale.append((clave, periodo, "falta " + " y ".join(x["falta"])))
                continue
            try:  # con su origen: si otra petición la emite a la vez, la segunda no sale
                f = e.emitir(x["datos"], hoy, origen={"honorarios": clave, "periodo": periodo})
            except NoSePuede as err:
                sale.append((clave, periodo, str(err)))
                continue
            with self.d.turno():
                h = self._todo()
                h["emitidas"].setdefault(clave, {})[periodo] = f["numserie"]
                self._guardar(h)
            self.d.apuntar(
                quien,
                "honorarios-emitir",
                clave,
                {"periodo": periodo, "numserie": f["numserie"]},
            )
            sale.append((clave, periodo, f["numserie"]))
        return sale

    # --- lo emitido y su cobro ---
    def emitidas(self, hoy=None):
        """[{clave, nombre (el de la factura), periodo, numserie, fecha, a_pagar, queda, rectificativas, cobrada (fecha o ""), dias}] de lo
        facturado, de lo más nuevo a lo más viejo. `a_pagar`: lo que es la factura con sus rectificativas; `queda`: lo que falta por cobrar (lo que se
        remesa). «en_banco»: lo que ha entrado por ella en el banco del despacho y el último día; «de_banco»: que está cobrada lo dice solo él; «propuesta»: la
        entrada que parece ser su cobro y espera a que lo diga una persona (`_del_banco`); «recibo»: la remesa en la que va el de otra factura suya del mismo
        periodo que se anuló."""
        from .emitir import Emision, la_de_aqui

        hoy = hoy or date.today()
        h, b = self._todo(), self.propia()
        if b is None:
            return []
        facturas = {f["numserie"]: f for f in Emision(b).todas()}
        del_banco, propuestas, _ = self._del_banco(b)
        recibos, rectifican = self._de_anuladas(h, facturas.values()), {}
        for f in facturas.values():
            for r in ([] if f["anulada"] else f.get("rectificadas") or []):
                if la_de_aqui(r, facturas):
                    rectifican.setdefault(r["numserie"], []).append(f)

        def neto(f):  # con lo que le quitan (o le añaden) sus rectificativas, y las de estas
            return round(f.get("a_pagar", f["total"]) + sum(neto(r) for r in rectifican.get(f["numserie"], [])), 2)

        sale = []
        for clave, periodos in self._hechas(h).items():
            for periodo, numserie in periodos.items():
                f = facturas.get(numserie)
                if not f or f["anulada"]:
                    continue
                entra = del_banco.get(numserie, [])
                queda = 0 if h["cobros"].get(numserie) else round(neto(f) - sum(n for _, n in entra), 2)
                cobrada = h["cobros"].get(numserie) or (max(d for d, _ in entra) if entra and queda <= 0 else "")
                sale.append(
                    {
                        "clave": clave,
                        "nombre": f["destinatario"]["nombre"],
                        "periodo": periodo,
                        "texto": nombre_periodo(periodo),
                        "numserie": numserie,
                        "fecha": f["fecha"],
                        "a_pagar": neto(f),
                        "queda": queda,
                        "rectificativas": [r["numserie"] for r in rectifican.get(numserie, [])],
                        "cobrada": cobrada,
                        **({"de_banco": True} if cobrada and numserie not in h["cobros"] else {}),
                        **({"en_banco": {"dia": max(d for d, _ in entra), "importe": round(sum(n for _, n in entra), 2)}} if sum(n for _, n in entra) > .005 else {}),
                        "dias": 0
                        if cobrada
                        else (hoy - date.fromisoformat(f["fecha"])).days,
                        **({"propuesta": propuestas[numserie]} if numserie in propuestas and not cobrada else {}),
                        **({"recibo": recibos[clave, periodo]} if (clave, periodo) in recibos else {}),
                    }
                )
        return sorted(sale, key=lambda x: (x["fecha"], x["numserie"]), reverse=True)

    @staticmethod
    def _del_banco(b):
        """De lo que hay en el banco del despacho: ({número: [(día, importe)]} de lo cobrado con una transferencia; {número: {movimiento, fecha, facturas, visto}} de las entradas que
        parecen el cobro de una o varias y nadie lo ha dicho («visto»: cómo estaba, para `Banco.viendo`); {número: día} de los recibos que se han dicho devueltos allí). El abono de una remesa no va aquí: marca la remesa."""
        from .banco import Banco

        e = Banco(b).emparejado()
        cobrado, propuestas, devueltos, falta = {}, {}, {}, {f["id"]: f["falta"] for f in e["emitidas"]}
        for m in sorted(e["movimientos"], key=lambda m: (m["fecha"], m["id"])):
            s = e["sale"].get(m["id"], {})
            for n, importe in (s.get("cobra") or {}).items():
                cobrado.setdefault(n, []).append((m["fecha"], importe))
            if s.get("recibo"):
                devueltos[s["recibo"]] = m["fecha"]
        for m in e["movimientos"]:
            for ids in e["sale"].get(m["id"], {}).get("opciones") or () if m["importe"] > 0 else ():
                if abs(sum(falta[n] - sum(x for _, x in cobrado.get(n, ())) for n in ids) - m["importe"]) < .005:
                    for n in ids:
                        propuestas.setdefault(n, {"movimiento": m["id"], "fecha": m["fecha"], "facturas": ids, "visto": a_la_vez.corta(m["decision"])})
        return cobrado, propuestas, devueltos

    @staticmethod
    def _abonado(h, r, numserie):
        """El día en que el banco abonó el recibo de esa factura, con toda la remesa o por separado; vacío si no consta."""
        return r.get("abonada") or (h["cobros"].get(numserie, "") if numserie in r.get("por_partes", ()) else "")

    def _de_anuladas(self, h, facturas):
        """{(cliente, periodo): {factura, remesa, cargo, cobrado (el día en que lo abonó, si ya consta)}} de las facturas anuladas cuyo recibo sigue en una remesa: el banco lo cobra
        igual, y si la de ese periodo se vuelve a hacer no se le puede cobrar otra vez."""
        van = self._en_remesa(h)
        return {(o["honorarios"], o["periodo"]): {"factura": f["numserie"], "remesa": r["id"], "cargo": r["cargo"], "cobrado": self._abonado(h, r, f["numserie"])}
                for f in facturas if f["anulada"] and "honorarios" in (o := f.get("origen") or {}) and (r := van.get(f["numserie"]))}

    @en_turno
    def cobrar(self, numserie, fecha="", quien="persona", hoy=None):
        """Marca una factura de honorarios como cobrada ese día (o, con `fecha` vacía, como no cobrada)."""
        h = self._todo()
        if not any(numserie in p.values() for p in self._hechas(h).values()):
            raise NoSe(f"La {numserie} no es una factura de honorarios.")
        if numserie not in h["cobros"] and (x := next((x for x in self.emitidas(hoy) if x["numserie"] == numserie and x["cobrada"]), None)):
            raise NoSe(f"El cobro de la {numserie}, el {fecha_escrita(x['cobrada'])}, sale del extracto del banco: si no es suyo, deshazlo en «Banco».")
        if fecha:
            h["cobros"][numserie] = _dia(fecha, "del cobro", hoy)
        else:
            h["cobros"].pop(numserie, None)
        self._guardar(h)
        self.d.apuntar(
            quien,
            "honorarios-cobro",
            detalle={"numserie": numserie, "cobrada": bool(fecha)},
        )

    # --- remesas SEPA (adeudos directos) ---
    @en_turno
    def poner_acreedor(self, iban, bic="", sufijo="000", visto=None):
        """La cuenta del despacho en la que se abonan las remesas, el BIC (opcional en SEPA) y el sufijo del identificador de acreedor
        (lo da el banco; normalmente 000). `visto`: su «marca» en la página (`a_la_vez.sigue_igual`)."""
        from .ficheros_aeat import iban_valido

        iban = re.sub(r"\s", "", iban or "").upper()
        if not iban_valido(iban):
            raise NoSe("El IBAN del despacho no es válido.")
        if not re.fullmatch(r"[A-Z0-9]{3}", sufijo or ""):
            raise NoSe("El sufijo del acreedor son tres letras o cifras (normalmente 000).")
        bic = (bic or "").strip().upper()
        if bic and not re.fullmatch(r"[A-Z]{6}[A-Z2-9][A-NP-Z0-9]([A-Z0-9]{3})?", bic):  # el del esquema: ni 0, ni 1, ni la letra O donde no van
            raise NoSe("El BIC tiene 8 u 11 caracteres: seis letras, dos letras o cifras (la segunda no es la letra O) y, si acaso, tres más.")
        h = self._todo()
        sigue_igual(visto, corta(h["acreedor"]), "La cuenta del despacho")
        h["acreedor"] = {"iban": iban, "bic": bic, "sufijo": sufijo}
        self._guardar(h)

    def _en_remesa(self, h):
        """{numserie: remesa} de las facturas que van en una remesa no devuelta."""
        return {n: r for r in h["remesas"] for n in r["adeudos"] if n not in r.get("devueltas", [])}

    def por_remesar(self, hoy=None, emitidas=None):
        """[{clave, numserie, importe, nombre, iban, mandato, fecha_mandato}] de lo emitido sin cobrar, de clientes domiciliados y que no
        van ya en una remesa (ni ella ni la que se anuló de su mismo periodo). `emitidas`: lo de `emitidas`, si ya se tiene. «propuesta»: la entrada del
        banco que parece su cobro, que nadie ha dicho todavía: con el recibo se le cobraría dos veces."""
        h = self._todo()
        ya = self._en_remesa(h)
        nombres = {c["clave"]: c["nombre"] for c in self.d.clientes()}
        sale = []
        for x in self.emitidas(hoy) if emitidas is None else emitidas:
            crudo = h["clientes"].get(x["clave"])
            # una factura rectificada entera no tiene nada que cobrar
            if x["cobrada"] or x["numserie"] in ya or x.get("recibo") or not crudo or not crudo.get("iban") or x["queda"] <= 0:
                continue
            c = self.leer(crudo)
            sale.append({"clave": x["clave"], "numserie": x["numserie"], "texto": x["texto"], "importe": x["queda"],
                         "nombre": nombres.get(x["clave"]) or x["nombre"], "iban": c["iban"], "mandato": c["mandato"],
                         "fecha_mandato": c["mandato_fecha"].isoformat(), **({"propuesta": x["propuesta"]} if x.get("propuesta") else {})})
        return sorted(sale, key=lambda x: (x["clave"], x["numserie"]))

    @en_turno
    def remesar(self, fecha_cargo, hoy=None, quien="persona"):
        """Prepara la remesa de todo lo que hay por remesar, con cargo ese día. Escribe el fichero en `<carpeta del despacho>/remesas/` y
        devuelve {id, fichero, importe, n}. FRST el primer adeudo de cada mandato; RCUR los siguientes."""
        from datetime import datetime

        from . import sepa

        hoy = hoy or date.today()
        b = self.propia()
        h = self._todo()
        if b is None:
            raise NoSe("Falta la carpeta del despacho (`despacho honorarios propia <carpeta>`).")
        if not h["acreedor"].get("iban"):
            raise NoSe("Falta la cuenta del despacho en la que se abonan las remesas.")
        try:
            cargo = date.fromisoformat(fecha_iso(fecha_cargo) or fecha_cargo)
        except ValueError:
            raise NoSe("Falta la fecha de cargo: el día en que el banco cobrará los recibos, como 05/02/2026.") from None
        if cargo <= hoy:
            raise NoSe("La fecha de cargo tiene que ser posterior a hoy (el banco la necesita con días de antelación).")
        lista = self.por_remesar(hoy)
        if not lista:
            raise NoSe("No hay nada por remesar: facturas de clientes domiciliados sin cobrar ni en otra remesa.")
        for x in lista:  # lo guardado antes de comprobarse al escribirlo
            if mal := _mandato_mal(x["mandato"], date.fromisoformat(x["fecha_mandato"]), hoy):
                raise NoSe(f"{x['nombre']}: {mal}. Corrígelo en sus honorarios antes de preparar la remesa.")
        # un mandato ya usado (en un adeudo no devuelto) va como RCUR; si el primero se devolvió, el siguiente vuelve a ser FRST. Cada
        # remesa guarda con qué mandato fue cada adeudo: el cliente puede haber firmado otro después. En las de antes, el que tiene ahora
        usados = {r.get("mandatos", {}).get(n) or h["clientes"].get(k, {}).get("mandato") for r in h["remesas"] for n, k in r.get("clientes", {}).items()
                  if n not in r.get("devueltas", [])}
        adeudos = []
        for x in lista:
            adeudos.append(x | {"id": x["numserie"], "secuencia": "RCUR" if x["mandato"] in usados else "FRST",
                                "concepto": f"Factura {x['numserie']}: honorarios {x['texto']}"})
            usados.add(x["mandato"])  # con dos facturas del mismo mandato en su primera remesa, el primer adeudo es uno solo
        # nunca un número ya usado, ni un fichero que ya está (al volver a una copia de lo del despacho): puede estar en el banco
        hechas = [*h["remesas"], *h["anuladas"]]
        carpeta, n = privado.carpeta(b.carpeta / "remesas"), len(hechas) + 1
        while (ident := f"REM-{hoy.strftime('%Y%m%d')}-{n:03d}") in {r["id"] for r in hechas} or (carpeta / f"{ident}.xml").exists():
            n += 1
        negocio = b.negocio
        xml = sepa.remesa({"nombre": negocio["nombre"], "nif": negocio["nif"], **h["acreedor"]}, cargo.isoformat(), adeudos, ident,
                          datetime.now().isoformat(timespec="seconds"))
        fichero = carpeta / f"{ident}.xml"
        privado.sustituir(fichero, xml)  # lleva las cuentas y los nombres de los clientes: solo para quien usa el programa
        h["remesas"].append({"id": ident, "cargo": cargo.isoformat(), "creada": hoy.isoformat(), "fichero": str(fichero),
                             "adeudos": {x["numserie"]: x["importe"] for x in lista}, "clientes": {x["numserie"]: x["clave"] for x in lista},
                             "mandatos": {x["numserie"]: x["mandato"] for x in lista}, "abonada": "", "devueltas": []})
        self._guardar(h)
        importe = round(sum(x["importe"] for x in lista), 2)
        self.d.apuntar(quien, "honorarios-remesa", detalle={"remesa": ident, "adeudos": len(lista)})
        return {"id": ident, "fichero": str(fichero), "importe": importe, "n": len(lista)}

    @en_turno
    def anular(self, ident, quien="persona"):
        """Una remesa que no se ha llegado a mandar al banco (mal el día del cargo, faltaba alguien): sus facturas vuelven a estar por remesar. Su fichero se
        queda con «anulada» en el nombre, para que no se suba sin querer."""
        h = self._todo()
        r = next((x for x in h["remesas"] if x["id"] == ident), None)
        if not r:
            raise NoSe(f"No hay ninguna remesa {ident}.")
        if r.get("abonada") or r["devueltas"] or r.get("por_partes"):
            raise NoSe(f"La {ident} ya ha pasado por el banco: no se puede anular. Si le devuelven un recibo, márcalo como devuelto.")
        h["remesas"].remove(r)
        h["anuladas"].append(r)
        fichero = Path(r["fichero"])
        if fichero.exists():
            privado.poner(fichero, fichero.with_name(f"{ident} anulada.xml"))
        self._guardar(h)
        self.d.apuntar(quien, "honorarios-remesa-anulada", detalle={"remesa": ident})

    @en_turno
    def abonar(self, ident, fecha, quien="persona", hoy=None):
        """El banco ha abonado la remesa ese día: sus facturas (menos las devueltas) quedan cobradas. Con `fecha` vacía se quita un abono
        apuntado por error: vuelven a estar sin cobrar."""
        fecha = _dia(fecha, "del abono", hoy) if fecha else ""
        h = self._todo()
        r = next((x for x in h["remesas"] if x["id"] == ident), None)
        if not r:
            raise NoSe(f"No hay ninguna remesa {ident}.")
        antes, r["abonada"] = r.get("abonada") or "", fecha
        del_banco = {x["numserie"] for x in self.emitidas(hoy) if x.get("de_banco")}  # ya la había pagado con una transferencia: sigue siendo su cobro
        for n in r["adeudos"]:
            # solo se mueve lo que estaba sin cobrar o se cobró con este mismo abono (al corregir su día o quitarlo): lo que se cambió a
            # mano en su factura, antes o después (cobrada otro día, o no cobrada), se queda como está
            if n not in r["devueltas"] and n not in del_banco and h["cobros"].get(n, "") == antes:
                h["cobros"][n] = fecha
        h["cobros"] = {n: f for n, f in h["cobros"].items() if f}
        self._guardar(h)
        self.d.apuntar(quien, "honorarios-remesa-abonada", detalle={"remesa": ident, "abonada": bool(fecha)})

    @en_turno
    def abonar_parte(self, ident, numeros, fecha, antes="", quien="persona"):
        """El banco abona por separado algunos recibos de una remesa (uno a uno, o los primeros de cada mandato aparte de los demás): sus facturas quedan cobradas ese día, y en la
        remesa, «por_partes». Con `fecha` vacía se quita lo que se dijo: las que siguen cobradas el día de `antes`."""
        h = self._todo()
        r = next((x for x in h["remesas"] if x["id"] == ident), None)
        if not r:
            raise NoSe(f"No hay ninguna remesa {ident}.")
        suyas = [n for n in numeros if n in r["adeudos"] and n not in r["devueltas"] and h["cobros"].get(n, "") == antes]
        h["cobros"] = {n: f for n, f in (h["cobros"] | dict.fromkeys(suyas, fecha)).items() if f}
        r["por_partes"] = sorted({*r.get("por_partes", ()), *numeros} if fecha else {*r.get("por_partes", ())} - {*numeros})
        self._guardar(h)
        self.d.apuntar(quien, "honorarios-remesa-abonada", detalle={"remesa": ident, "abonada": bool(fecha), "recibos": len(numeros)})

    @en_turno
    def devolver(self, numserie, quien="persona", hoy=None):
        """El banco ha devuelto ese recibo: la factura vuelve a estar sin cobrar (y se puede volver a remesar o cobrar de otro modo). Antes de su día no puede ser."""
        h = self._todo()
        r = next((x for x in h["remesas"] if numserie in x["adeudos"] and numserie not in x["devueltas"]), None)
        if not r:
            raise NoSe(f"La {numserie} no va en ninguna remesa.")
        if r["cargo"] > (hoy or date.today()).isoformat():
            raise NoSe(f"El recibo de la {numserie} se cobra el {fecha_escrita(r['cargo'])}: hasta ese día el banco no lo puede haber devuelto. Si la remesa no se ha mandado, anúlala.")
        r["devueltas"].append(numserie)
        if (dia := h["cobros"].pop(numserie, "")) and dia != r.get("abonada"):  # se había marcado a mano, con otro día: por si se deshace
            r.setdefault("cobradas_antes", {})[numserie] = dia
        self._guardar(h)
        self.d.apuntar(quien, "honorarios-recibo-devuelto", detalle={"numserie": numserie})

    @en_turno
    def no_devuelto(self, numserie, quien="persona"):
        """Se marcó como devuelto por error: vuelve a estar en su remesa, y cobrado si ya lo estaba. Si después se ha puesto en otra, no: irían los dos recibos."""
        h = self._todo()
        r = next((x for x in reversed(h["remesas"]) if numserie in x["devueltas"]), None)
        if not r:
            raise NoSe(f"El recibo de la {numserie} no está marcado como devuelto.")
        if otra := self._en_remesa(h).get(numserie):
            raise NoSe(f"La {numserie} ya va otra vez en la remesa {otra['id']}: si esa no se ha mandado al banco, anúlala antes.")
        r["devueltas"].remove(numserie)
        if dia := r.get("cobradas_antes", {}).pop(numserie, "") or r.get("abonada"):
            h["cobros"].setdefault(numserie, dia)
        self._guardar(h)
        self.d.apuntar(quien, "honorarios-recibo-no-devuelto", detalle={"numserie": numserie})

    def en_remesas(self):
        """{número: {remesa, cargo, cobrado (el día en que lo abonó, si ya consta)}} de las facturas cuyo recibo va en una remesa: si se anulan, el banco lo cobra igual, y al ir a
        anularla se avisa."""
        h = self._todo()
        return {n: {"remesa": r["id"], "cargo": r["cargo"], "cobrado": self._abonado(h, r, n)} for n, r in self._en_remesa(h).items()}

    def recibos(self):
        """[{factura, remesa, importe, cargo, devuelto, abonada}] de los que van en las remesas, para decir en «Banco» cuál es el que ha devuelto el banco (`Banco._de_remesas`)."""
        return [{"factura": n, "remesa": r["id"], "importe": importe, "cargo": r["cargo"], "devuelto": n in r.get("devueltas", ()), "abonada": bool(r.get("abonada"))}
                for r in self._todo()["remesas"] for n, importe in r["adeudos"].items()]

    def reparto(self, ident, importe):
        """{factura: cuánto} de lo que entró con el abono de una remesa: todos sus recibos o, si el banco la abonó ya sin los devueltos, los demás."""
        r = next((r for r in self._todo()["remesas"] if r["id"] == ident), {"adeudos": {}})
        quedan = {n: x for n, x in r["adeudos"].items() if n not in r["devueltas"]} if r["adeudos"] else {}
        return next((dict(x) for x in (r["adeudos"], quedan) if abs(sum(x.values()) - importe) < .005), {})

    def cobradas(self):
        """({número: día} de lo que se ha marcado como cobrado, {los que se cobraron con el abono de su remesa, que ya se ha dicho o en el banco es una sola entrada por todos})."""
        h = self._todo()
        van = self._en_remesa(h)
        return h["cobros"], {n for n, dia in h["cobros"].items() if n in van and (van[n].get("abonada") == dia or n in van[n].get("por_partes", ()))}

    def fichero_de(self, ident, b=None):
        """Dónde está el fichero de una remesa hecha, para subirlo al banco; None si ya no está donde se dejó. `b`: la carpeta del despacho, si ya se tiene."""
        b = b or self.propia()
        if b is None or ident not in {r["id"] for r in self._todo()["remesas"]}:
            return None
        f = b.carpeta / "remesas" / f"{ident}.xml"
        return f if f.is_file() else None

    def abonos_del_banco(self, hoy=None):
        """{id de remesa: fecha} de las remesas sin abonar con una entrada en el extracto del despacho del mismo importe, desde el día del
        cargo y hasta 10 días después: propuesta para que una persona la dé por abonada. El banco la abona entera y cobra después lo
        devuelto, o ya sin ello: vale cualquiera de los dos importes. Una entrada es de una sola remesa (con una cuota fija, todas suman igual)."""
        from .banco import Banco

        b, h = self.propia(), self._todo()
        if b is None:
            return {}
        # la devuelta entera (también la que no se llegó a mandar al banco y se ha rehecho) ya no espera ningún abono
        pendientes = [r for r in h["remesas"] if not r["abonada"] and {*r["adeudos"]} - {*r["devueltas"]}]
        if not pendientes:
            return {}
        años = {a for r in pendientes for a in (r["cargo"][:4], self._hasta(r)[:4])}  # con cargo el 30 de diciembre se abona en enero
        abonos = self.abonos([e for a in sorted(años) for e in Banco(b).entradas(a)])
        return {r["id"]: abonos[r["id"]]["fecha"] for r in pendientes if r["id"] in abonos}

    @staticmethod
    def _hasta(r):
        return (date.fromisoformat(r["cargo"]) + timedelta(days=10)).isoformat()

    def abonos(self, entradas):
        """{id de remesa: la entrada del banco (de esas) que es su abono}, también de las que ya están abonadas (`abonos_del_banco`)."""
        sale, quedan = {}, list(entradas)
        # primero las que ya están abonadas, para que su entrada no se proponga para otra; después las demás, por su día de cargo
        for r in sorted((r for r in self._todo()["remesas"] if r["abonada"] or {*r["adeudos"]} - {*r["devueltas"]}), key=lambda r: (not r["abonada"], r["cargo"])):
            importes = {round(sum(r["adeudos"].values()), 2), round(sum(v for n, v in r["adeudos"].items() if n not in r["devueltas"]), 2)}
            suyas = [e for e in quedan if round(e["importe"], 2) in importes and r["cargo"] <= e["fecha"] <= self._hasta(r)]
            if e := next((e for e in suyas if e["fecha"] == r["abonada"]), suyas[0] if suyas else None):
                quedan.remove(e)
                sale[r["id"]] = e
        return sale

    def sin_cobrar(self, hoy=None):
        """{clave: {"n", "importe", "vencidas", "vencido"}} de lo emitido sin cobrar, para el tablero; «vencidas»: con más de 30 días, y su importe."""
        sale = {}
        for x in self.emitidas(hoy):
            if x["queda"] <= 0:
                continue
            s = sale.setdefault(x["clave"], {"n": 0, "importe": 0.0, "vencidas": 0, "vencido": 0.0})
            s["n"] += 1
            s["importe"] = round(s["importe"] + x["queda"], 2)
            if x["dias"] > VENCIDA:
                s["vencidas"] += 1
                s["vencido"] = round(s["vencido"] + x["queda"], 2)
        return sale

    def de_antiguos(self, hoy=None):
        """Lo que deben los que ya no son clientes, sumado ({"n", "importe"}; vacío si nada): sin fila en el tablero, no salía en él."""
        ahora = self.d._leer()["clientes"]
        suyos = [x for clave, x in self.sin_cobrar(hoy).items() if clave not in ahora]
        return {"n": sum(x["n"] for x in suyos), "importe": round(sum(x["importe"] for x in suyos), 2)} if suyos else {}

    def ver(self, hoy=None):
        """Lo que enseña la pantalla de honorarios."""
        self._mirando = b = self.propia()
        try:
            return self._ver(None, hoy) if b is None else quieta(self._ver)(b, hoy)
        finally:
            self._mirando = None

    def _ver(self, b, hoy):
        from .emitir import Emision

        h = self._todo()
        clientes, emitidas, hoy = self.d.clientes(), self.emitidas(hoy), hoy or date.today()
        anuladas, devueltos = ({f["numserie"] for f in Emision(b).todas() if f["anulada"]}, self._del_banco(b)[2]) if b and h["remesas"] else ((), {})
        por_numero = {x["numserie"]: x for x in emitidas}

        def ya_cobradas(r):  # antes del día del cargo, por el banco o, mientras la remesa no se abone, a mano: con el recibo se le cobra dos veces
            sale = {}
            for n, importe in r["adeudos"].items():
                x, dia = por_numero.get(n), ""
                if x and n not in r["devueltas"]:
                    if (e := x.get("en_banco")) and importe > x["a_pagar"] - e["importe"] + .005:  # lo que se había pagado en parte ya no va en el recibo
                        dia = e["dia"]
                    elif not e and not r.get("abonada"):
                        dia = x["cobrada"]
                if dia and dia < r["cargo"]:
                    sale[n] = dia
            return sale
        return {
            "propia": h["propia"],
            "primera_de_prueba": Emision(b).primera_de_prueba() if b else "",
            "clientes": [
                {
                    "clave": c["clave"],
                    "nombre": c["nombre"],
                    "nif": c["nif"],
                    "honorarios": h["clientes"].get(c["clave"], {}),
                    "marca": corta(h["clientes"].get(c["clave"], {})),
                }
                for c in clientes
            ],
            "por_facturar": [
                {k: v for k, v in x.items() if k != "datos"}
                for x in self.por_facturar(hoy)
            ],
            "emitidas": emitidas,
            "periodos": PERIODOS,
            "al": AL,
            "vencida": VENCIDA,
            "acreedor": h["acreedor"],
            "acreedor_marca": corta(h["acreedor"]),
            "por_remesar": self.por_remesar(hoy, emitidas),
            # `pasada`: ya ha llegado el día del cargo; `anuladas`: las facturas que se han anulado y su recibo sigue ahí; `ya_cobradas`: las que se habían cobrado antes de otra
            # forma, y qué día; `en_banco`: los devueltos que se han dicho en «Banco»
            "remesas": [r | {"importe": round(sum(v for n, v in r["adeudos"].items() if n not in r["devueltas"]), 2), "esta": self.fichero_de(r["id"], b) is not None,
                             "pasada": r["cargo"] <= hoy.isoformat(), "anuladas": [n for n in r["adeudos"] if n in anuladas and n not in r["devueltas"]],
                             "ya_cobradas": ya_cobradas(r), "en_banco": {n: devueltos[n] for n in r["devueltas"] if n in devueltos}}
                        for r in reversed(h["remesas"])],
            "abonos": self.abonos_del_banco(hoy),
        }
