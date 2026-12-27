"""Venir de otro programa (o de la gestoría) a mitad de año: los justificantes de lo que ya se presentó y los libros de aquel programa, todo de una vez.

Una persona deja los ficheros y el programa dice qué es cada uno, qué trae de cada trimestre y si cuadra con lo presentado (`Venida.ver`). Nada se guarda
hasta que lo dice ella (`Venida.traer`), con una copia antes. De los libros salen las ventas y los gastos sin factura (`importar`), las compras
(`del_libro`), los bienes (`libro_bienes`), el tipo de gasto de cada proveedor y qué facturas iban en cada trimestre presentado (`presentados.incluidas`).

El libro del IVA y el del IRPF se completan uno con otro: solo el del IRPF lleva las retenciones y lo que no es una venta, y solo el del IVA dice por qué
algo no lleva IVA y, en el criterio de caja, cuándo se cobró y se pagó cada factura. Se entiende el formato de Hacienda, que lo sacan todos los programas, el
de Tugesto y, por sus títulos, cualquier otro Excel o CSV (`importar`).

Lo que se hace con el IVA de las compras depende de cómo es el negocio (`COMO`). Si en «Datos del año» no hay nada escrito, se propone lo que se ve en los
propios ficheros (`Venida._como`: un 131 es de módulos; compras con recargo que no se deduce, de un comercio en recargo…) y la persona lo cambia si no es así."""
import hashlib
import re
from collections import Counter
from datetime import date
from pathlib import Path
from threading import RLock

from . import copias, del_libro, importar, inicio, libro_bienes, presentados
from .apuntes import ACTIVIDADES, FORMAS, METODOS_IRPF, REGIMENES_IVA, SIN_303
from .comprobar import fecha_escrita, retencion
from .hoja_propia import MARCAS, Notas
from .importes import cantidad, coma, eur, solo_codigo, solo_codigo_nif

MAXIMO, CUANTOS = 20_000_000, 80  # lo que puede pesar un fichero y cuántos caben de una vez
CLASES = ("ingresos", "gastos")
CUADRA = "El IVA del libro es el del 303."
# lo de «Datos del año» de lo que depende qué se hace con lo que se trae
COMO = {"forma": FORMAS, "regimen_iva": {k: v for k, v in REGIMENES_IVA.items() if k != "anual"}, "metodo_irpf": METODOS_IRPF, "criterio_caja": {"": "No", "si": "Sí"}}


def _seguidos(xs, hasta=8):
    from .pasos import seguidos

    xs = [str(x) for x in xs]
    return seguidos(xs[:hasta] + [f"{len(xs) - hasta} más"] if len(xs) > hasta else xs)


def _aparte(xs, hasta=8):
    """Frases que llevan comas, una detrás de otra."""
    return "; ".join(xs[:hasta]) + (f"; y {len(xs) - hasta} más" if len(xs) > hasta else "")


def _cuantas(n, una, varias):
    return f"{n} {una if n == 1 else varias}"


def _frase(texto):
    return f"{texto[:1].upper()}{texto[1:]}."


def mirar(nombre, crudo, de=""):
    """Qué es un fichero y lo que trae. `de`: «ingresos» o «gastos», cuando lo ha dicho la persona porque el libro no lo dice."""
    x = {"id": hashlib.sha256(crudo).hexdigest()[:16], "nombre": nombre, "que": "", "texto": "", "mal": "", "pregunta": False}
    if crudo[:3] == b"\xff\xd8\xff" or crudo[:4] == b"\x89PNG" or crudo[4:8] == b"ftyp" or (crudo[:4] == b"RIFF" and crudo[8:12] == b"WEBP"):
        return x | {"mal": "Es una foto. Aquí van los libros en Excel y los justificantes en PDF; las fotos de facturas, en la carpeta del negocio."}
    en_pdf = b"%PDF" in crudo[:1024]
    if en_pdf or presentados.es_fichero(crudo):
        try:
            j = presentados.leer_justificante(crudo, "Este PDF") if en_pdf else presentados.leer_fichero(crudo, "Este fichero")
        except presentados.NoSeEntiende as e:
            por = str(e).partition(": ")[2]
            return x | {"mal": _mal_pdf(por) if en_pdf else _frase(por)}
        sale = _resultado(j["modelo"], j["casillas"])
        return x | {"que": "justificante", "j": j, "texto": f"{'Justificante' if en_pdf else 'Declaración'} del {j['modelo']} del {j['t']}T de {j['año']}: {eur(sale)}"
                                                            + (f", n.º {j['justificante']}" if j["justificante"] else "")}
    notas = Notas()
    try:
        hojas = importar.hojas(crudo, notas)
    except importar.NoSeEntiende as e:
        return x | {"mal": f"Este fichero {e}." if str(e).startswith("no es") else _frase(str(e))}
    suyas, hojas = [(t, f) for t, f in hojas if f], []
    for t, f in suyas:  # la que no dice de qué es, por el nombre del fichero o por lo que ha dicho la persona
        hojas.append((t if importar.de_que_es(t, f) else f"{t} {Path(nombre).stem}", f))
        notas.nombres[hojas[-1][0]] = notas.hoja(t)
    dicen = {importar.de_que_es(*h) for h in hojas} - {""}
    if not dicen and de:
        hojas, dicen = [(f"{t}{MARCAS[de]}", f) for t, f in suyas], {de}
    if not dicen and (suyos := _de_cuando_es(hojas)) is not None:
        return x | {"pregunta": True, "mal": "El libro no dice si es de ventas o de compras: elígelo.", "cuando": suyos}
    return x | _del_libro(hojas, dicen, notas)


def _mal_pdf(por):
    """Por qué no vale un PDF, y qué hacer con él."""
    if por.startswith("no se puede leer"):
        return "Este PDF no se puede abrir: está dañado o lleva contraseña."
    dicho = f"{'En este PDF' if por.startswith('no encuentro') else 'Este PDF'} {por}."
    return dicho + (" Si es una factura, su sitio es la carpeta del negocio: se lee en «Facturas»." if por.startswith("no parece") else "")


def _la_actividad(s):
    """(epígrafe, código y tipo) de la actividad que dicen los libros, si es una sola; si no, None."""
    return next(iter(s["actividades"])) if len(s["actividades"]) == 1 else None


def _dicha(actividad):
    epigrafe, act = actividad
    return (f"epígrafe {epigrafe}, " if epigrafe else "") + ACTIVIDADES[act].lower()


def _de_cuando_es(hojas):
    """Los trimestres de los que trae algo un libro que no dice de qué es; None si no es un libro."""
    try:
        return {*importar.leer_libro(hojas)[0]}
    except importar.NoSeEntiende:
        return None


def _ultimo_dia(j):
    """El último día para presentar lo de ese justificante."""
    from .resumen import plazo_retenciones, plazos

    if j["modelo"] in ("111", "115"):
        return plazo_retenciones(j["año"], j["t"])
    return next(dia for dia, año, t, _ in plazos(date(j["año"], 1, 1), date(j["año"] + 1, 3, 1)) if (año, t) == (j["año"], j["t"]))


def _resultado(modelo, casillas):
    from .libros import RESULTADO

    return casillas.get(RESULTADO[modelo], 0)


def _del_libro(hojas, dicen, notas):
    """Lo que trae un libro: {"ingresos", "otros": {(año, t): filas}, "compras": lo de `del_libro.leer` o None, "bienes", "cobros" y "pagos" en el criterio
    de caja…, "notas": lo que hay que decir de él}, con su "texto" o por qué "mal"."""
    trae = {"ingresos": {}, "otros": {}, "compras": None, "bienes": libro_bienes.leer(hojas), "notas": notas, "con_retencion": False, "amortizacion": 0, "sin_compras": "",
            "actividades": importar.actividades(hojas), "cobros": importar.leer_cobros(hojas, "ingresos"), "pagos": importar.leer_cobros(hojas, "gastos")[0]}
    por_que = []
    if "ingresos" in dicen or not dicen:
        try:
            trae["ingresos"], _ = importar.leer_libro(hojas, notas)
        except importar.NoSeEntiende as e:
            por_que.append(str(e))
    if "gastos" in dicen or not dicen:
        try:
            trae["otros"], _, _, trae["amortizacion"] = importar.leer_gastos(hojas, notas)
        except importar.NoSeEntiende as e:
            por_que.append(str(e))
        try:
            trae["compras"] = del_libro.leer(hojas, notas)
        except importar.NoSeEntiende as e:
            por_que.append(str(e))
            trae["sin_compras"] = str(e) if notas.con_numero else ""
    for titulo, filas in hojas:  # de las hojas con algo, las que no ha leído nadie
        if titulo not in notas.leidas and not (notas.de_programa and (len(filas) < 3 or "bien" in titulo.lower())):
            es, falta = {"ingresos": "parece de ventas y ", "gastos": "parece de compras o gastos y "}.get(importar.de_que_es(titulo, filas), ""), importar.que_le_falta(filas)
            notas.sin_leer.setdefault(titulo, es + (f"le falta una columna con {falta}" if falta else "no tiene los títulos de un libro (la fecha, el número, la base…)"))
    compras = trae["compras"] or {"filas": [], "aduana": []}
    ventas, otros = (sum(len(xs) if k == "otros" else len({_factura(x) for x in xs}) for xs in trae[k].values()) for k in ("ingresos", "otros"))
    trae["con_retencion"] = any(importar.con_retencion(f) for _, f in hojas)
    dichos = [_cuantas(n, *como) for n, como in ((ventas, ("factura emitida", "facturas emitidas")), (len(compras["filas"]) + len(compras["aduana"]), ("compra", "compras")),
                                                 (otros, ("gasto sin factura", "gastos sin factura")), (len(trae["bienes"]), ("bien", "bienes"))) if n]
    if not dichos and notas.malas:  # tiene sus títulos y ninguna fila se entiende: las fechas de otra manera, casi siempre
        una = next(iter(notas.malas.values()))
        return {"mal": f"De este libro no se entiende ninguna línea: mira la fecha y los importes. Por ejemplo, {notas.fila(una)}." + (
            " Esa fecha es un número: en el Excel, dale a su columna el formato de fecha." if re.match(r"\d{5}(?:,|$)", una["dice"]) else "")}
    if not dichos:
        return {"mal": "No parece un libro de facturas o de gastos: " + (por_que or ["no trae ninguna línea"])[0] + "."}
    return {"que": "libro", "trae": trae, "texto": f"Libro con {_seguidos(dichos)}"}


def _factura(x):
    return x["fecha"], solo_codigo(x["numero"]) or x["nombre"]


def _de_lo_mismo(viejo, nuevo):
    """Si dos ficheros que se llaman igual son el mismo con algún cambio, y vale el último: el mismo modelo del mismo trimestre, o un libro con al menos la mitad de los trimestres del
    otro. Si no, son de dos carpetas («1T/libro.xlsx» y «2T/libro.xlsx») y valen los dos. El que no se entiende no vale nada."""
    def de(x):
        if x["que"] == "justificante":
            return {(x["j"]["modelo"], x["j"]["año"], x["j"]["t"], x["j"]["nif"])}
        if x["que"] != "libro":
            return {("libro", *k) for k in x.get("cuando") or ()}
        t = x["trae"]
        return {("libro", *k) for c in ("ingresos", "otros") for k in t[c]} | {("libro", *_cuando(y)) for y in (t["compras"] or {"filas": ()})["filas"]}
    return 2 * len(de(viejo) & de(nuevo)) >= len(de(viejo))


class Venida:
    """Lo que una persona va dejando, en memoria y mirado junto. Uno por pantalla abierta."""

    def __init__(self, b):
        self.b, self.ficheros, self.dicho, self.hecho, self._turno = b, [], {}, None, RLock()  # `dicho`: cómo es el negocio, lo que ha cambiado la persona
        self.antes = None  # los ficheros y lo dicho de lo último que se ha traído, por si se deshace

    def dejar(self, nombre, crudo):
        """Un fichero más. El que ya estaba (el mismo contenido) no se pone dos veces, y el que se llama igual que otro y es de lo mismo (`_de_lo_mismo`) va en su lugar."""
        x = mirar(Path(nombre).name[:120], crudo)
        with self._turno:
            if any(y["id"] == x["id"] for y in self.ficheros):
                self.hecho = None
                return
            igual = next((i for i, y in enumerate(self.ficheros) if y["nombre"] == x["nombre"] and _de_lo_mismo(y, x)), None)
            if igual is None and len(self.ficheros) >= CUANTOS:
                raise ValueError("Son demasiados ficheros de una vez: trae estos y luego los demás.")
            self.hecho = None
            x |= {"crudo": crudo} if x["pregunta"] else {}  # solo hace falta otra vez si hay que decir de qué es
            if igual is None:
                self.ficheros.append(x)
            else:
                self.ficheros[igual] = x | {"en_lugar": True}

    def decir(self, i, de):
        """De qué es el libro que no lo dice."""
        with self._turno:
            self.ficheros = [mirar(x["nombre"], x["crudo"], de) | {"crudo": x["crudo"], "de": de, "en_lugar": x.get("en_lugar")} if x["id"] == i and x.get("crudo") and de in CLASES else x
                             for x in self.ficheros]

    def quitar(self, i=None):
        with self._turno:
            self.ficheros = [x for x in self.ficheros if i is not None and x["id"] != i]
            self.hecho = None
            if not self.ficheros:
                self.dicho = {}

    def decir_como(self, campo, valor):
        """Cómo es el negocio, si no es lo que se propone (`_como`)."""
        if valor not in COMO.get(campo, ()):
            raise ValueError("Eso no se conoce.")
        with self._turno:
            self.dicho[campo] = valor

    # ------------------------------------------------------------ todo junto

    def _junto(self):
        """Lo de todos los ficheros, cada cosa una vez."""
        s = {"ingresos": {}, "otros": {}, "compras": [], "bienes": [], "j": [], "libros": [], "aduana": [], "dos_veces": [], "nombradas": [], "cubre": set(), "con_retencion": False,
             "cobros": {}, "pagos": {}, "en_caja": set(), "sin_cobrar": [], "amortizacion": 0, "de_gastos": False, "actividades": Counter(), "distintas": [], "de_programa": False}
        for x in self.ficheros:
            if x["que"] == "justificante":
                s["j"].append(x["j"])
            if x["que"] != "libro":
                continue
            t = x["trae"]
            for c in ("ingresos", "otros"):
                s[c] = importar.unir(s[c], t[c], s["distintas"])
            s["bienes"] += [y for y in t["bienes"] if (y["fecha"], y["valor"], y["nombre"]) not in {(z["fecha"], z["valor"], z["nombre"]) for z in s["bienes"]}]
            s["con_retencion"] |= t["con_retencion"]
            s["en_caja"] |= t["cobros"][1]
            s["amortizacion"] += t["amortizacion"]
            s["actividades"] += t["actividades"]
            for c, suyos in (("cobros", t["cobros"][0]), ("pagos", t["pagos"])):
                for k, xs in suyos.items():  # el mismo cobro en dos libros es uno; dos iguales en uno son dos
                    s[c][k] = list((Counter(s[c].get(k)) | Counter(xs)).elements())
            if not (c := t["compras"]):
                continue
            s["compras"] = del_libro.juntar(s["compras"], [y | {"libro": x["nombre"]} for y in c["filas"]], s["distintas"])
            s["de_gastos"] |= c["de_gastos"]
            s["de_programa"] |= bool(c["filas"]) and t["notas"].de_programa
            s["cubre"] |= c["cubre"] | {("gastos" if c["de_gastos"] else "iva", *k) for k in t["ingresos"]}  # el de Hacienda lleva las ventas en su otra hoja
            s["libros"].append(x["nombre"])
            for k in ("aduana", "dos_veces", "nombradas"):
                s[k] += [y for y in c[k] if y not in s[k]]
        compradas = {x["compra"] for x in s["bienes"] if all(x["compra"])}
        s["compras"] = [x | {"inversion": True} if (x["nif"], solo_codigo(x["numero"])) in compradas else x for x in del_libro.por_donde_estan(s["compras"], s["nombradas"], s["cubre"])]
        self._cobradas(s)
        return s

    def _cobradas(self, s):
        """En el criterio de caja, cuándo se cobró cada venta, en su «Cobro». La que en el libro no está cobrada lleva el último día en que hay que declarar su
        IVA: sin nada escrito contaría como cobrada el día de la factura, en un trimestre que ya se presentó sin ella."""
        por = {}
        for xs in s["ingresos"].values():
            for x in xs:
                k = solo_codigo_nif(x["nif"]) or x["nombre"].upper(), solo_codigo(x["numero"]) or x["numero"], x["fecha"]
                if k in s["en_caja"] and importar.cuota_de(x):
                    por.setdefault(k, []).append(x)
        for k, xs in por.items():
            def total(x):
                return importar.cuota_de(x) + sum(cantidad(x.get(c) or "0") or 0 for c in ("base", "recargo"))
            entera, limite = round(sum(map(total, xs)), 2), f"{int(k[2][:4]) + 1}-12-31"
            for x in xs:
                retenido = (cantidad(x["retencion"] or "0") or 0) * (-1 if total(x) < 0 else 1)
                x["cobro"] = importar.cobro_escrito(s["cobros"].get(k, []), entera, round(total(x) - retenido, 2), limite)
            if xs[0]["cobro"].endswith(f"31/12/{limite[:4]}"):
                s["sin_cobrar"].append(f"{xs[0]['nombre']} {xs[0]['numero']}".strip())

    def _como(self, s):
        """Cómo es el negocio en los años de los que no hay nada escrito en «Datos del año»: {"años", "datos": {campo: valor}, "por": lo que se ha visto en los
        ficheros, "actividad"}, o None si no hay ninguno. Lo que ha dicho la persona vale más que lo que se ve."""
        from .atribucion import forma_de
        from .cuentas import AÑOS

        suyos = {k[0] for c in ("ingresos", "otros") for k in s[c]} | {_cuando(x)[0] for x in s["compras"]} | {j["año"] for j in s["j"]}
        años = [a for a in sorted(suyos & set(AÑOS)) if not any(self.b.hoja(a)["datos"].values())]
        if not años:
            return None
        datos, por, actividad = dict.fromkeys(COMO, ""), [], _la_actividad(s)
        ventas, con_iva = [x for xs in s["ingresos"].values() for x in xs], [x for x in s["compras"] if x["soportado"]]
        # con el IVA de las compras sin deducir, el negocio no presenta el 303: por qué, lo dice lo demás
        sin_deducir = bool(con_iva) and all(del_libro.partes(x)[0]["iva"] == 0 for x in con_iva) and not any(j["modelo"] == "303" for j in s["j"])
        if forma := forma_de(self.b.negocio["nif"]):
            datos["forma"] = forma
            por.append(f"un NIF que empieza por «{solo_codigo_nif(self.b.negocio['nif'])[0]}» es de una {'sociedad' if forma == 'sociedad' else 'comunidad de bienes o sociedad civil'}")
        if any(j["modelo"] == "131" for j in s["j"]):
            datos["metodo_irpf"] = "modulos"
            por.append("el 131 es el pago a cuenta de quien va por módulos")
        if any(j["modelo"] == "303" and any(j["casillas"].get(c) for c in ("47", "48", "50")) for j in s["j"]):
            datos |= {"regimen_iva": "simplificado", "metodo_irpf": "modulos"}
            por.append("el 303 lleva el IVA del régimen simplificado")
        elif sin_deducir and any(x["datos"].get("recargo") for x in s["compras"]):
            datos["regimen_iva"] = "recargo"
            por.append("las compras llevan recargo de equivalencia y su IVA no se deduce")
        elif sin_deducir and actividad and actividad[1].startswith("B"):
            datos["regimen_iva"] = "agricola"
            por.append("es una actividad del campo y el IVA de las compras no se deduce")
        elif sin_deducir and ventas and not any(map(importar.cuota_de, ventas)):
            datos["regimen_iva"] = "exento"
            por.append("ninguna venta lleva IVA y el de las compras no se deduce")
        elif s["en_caja"]:
            datos["criterio_caja"] = "si"
            por.append("el libro del IVA dice cuándo se cobra y se paga cada factura")
        if any(j["casillas"].get({"130": "16", "131": "12"}.get(j["modelo"])) for j in s["j"]):
            datos["vivienda"] = "si"
            por.append("los pagos a cuenta del IRPF llevan la rebaja por el préstamo de la vivienda")
        return {"años": años, "datos": datos | self.dicho, "por": f"Se ve en los ficheros: {'; '.join(por)}." if por else "", "actividad": _dicha(actividad) if actividad else ""}

    def _datos(self, como, años):
        """{año: lo de «Datos del año»}, con lo que se va a escribir en los que no tienen nada."""
        return {a: como["datos"] if como and a in como["años"] else self.b.hoja(a)["datos"] for a in años}

    def _no_puede_ser(self, como):
        """Por qué el negocio no puede ser así (una sociedad en módulos…), o «»."""
        from .apuntes import leer

        if not como:
            return ""
        hoja = self.b.hoja(como["años"][-1])
        errores = leer(hoja | {"datos": hoja["datos"] | como["datos"]}, como["años"][-1])[-1]
        return next((_frase(e["texto"]) for e in errores if e["lista"] == "datos" and e["campo"] in COMO), "")

    def _nuevos(self, justificantes, como=None):
        """Los justificantes que aún no se han apuntado, y {(año, t): {modelo: (lo que dijo, si ya estaba)}} con los que sí."""
        por, cierres = presentados.por_trimestres(self.b, justificantes, self._datos(como, como["años"]) if como else None), self.b.cierres
        nuevos, dicen = [], {}
        for año, ts in cierres.items():
            for t, c in ts.items():
                if c.get("externo"):
                    suyos = {m: (x, True) for m, x in presentados.guardados(c).items()} | {f"130 {n}": (x, True) for n, x in (c.get("participes") or {}).items() if x}
                    dicen[año, t] = suyos
        for (año, t), modelos in por.items():
            c = cierres.get(año, {}).get(t)
            if c is not None and not c.get("externo"):
                raise presentados.NoSeEntiende(f"El {t}T de {año} ya está marcado como presentado en este programa: quita su justificante de aquí, o esa marca en el trimestre.")
            for cual, j in modelos.items():
                if cual not in dicen.setdefault((año, t), {}):
                    nuevos.append(j)
                    dicen[año, t][cual] = j["casillas"], False
        return nuevos, dicen

    def ver(self, sustituir=False):
        """Lo que se enseña antes de traerlo: los ficheros, qué hay de cada trimestre, los avisos y, si algo lo impide, qué."""
        with self._turno:
            s = self._junto()
            como = self._como(s)
            error = self._no_puede_ser(como)
            try:
                nuevos, dicen = self._nuevos(s["j"], como)
            except presentados.NoSeEntiende as e:
                nuevos, dicen, error = [], {}, error or str(e)
            trimestres = self._trimestres(s, dicen, sustituir, como)
            hay = bool(nuevos or s["bienes"] or any(x[c] for x in trimestres for c in ("ingresos", "compras", "otros")))
            with self.b._db() as db:
                sin_papel = len(del_libro.sin_papel(db))
            return {"negocio": self.b.negocio["nombre"], "sin_papel": sin_papel, "hecho": self.hecho, "error": error, "puede": hay and not error,
                    "ficheros": [{k: x.get(k) or "" for k in ("id", "nombre", "que", "texto", "mal", "de", "en_lugar")} | {"pregunta": x["pregunta"] or bool(x.get("de"))} for x in self.ficheros],
                    "trimestres": trimestres, "bienes": len(s["bienes"]), "avisos": self._avisos(s, trimestres, como, dicen), "como": como,
                    "opciones": {c: [[k, v] for k, v in xs.items()] for c, xs in COMO.items()} if como else {},
                    # lo que ya está escrito a mano en algún trimestre, o vino de otro libro y nadie lo ha tocado: se puede poner lo de este en su lugar
                    "escritos": sustituir or any(x[c] and x[c]["cambiaria"] for x in trimestres for c in ("ingresos", "compras", "otros"))}

    def _trimestres(self, s, dicen, sustituir, como=None):
        from .cuentas import AÑOS

        filas = {}

        def de(año, t):
            return filas.setdefault((año, t), {"año": año, "t": t, "ingresos": None, "compras": None, "otros": None, "modelos": [], "cuadre": ""})
        for c in ("ingresos", "otros"):
            quitan = importar.las_que_se_quitan(self.b, s[c], c, s["con_retencion"]) if sustituir else {}
            falta = importar.lo_que_falta(self.b, s[c], c, sustituir, s["con_retencion"])

            def cuantas(xs):
                return len({_factura(x) for x in xs}) if c == "ingresos" else len(xs)
            for (año, t), xs in s[c].items():
                no = importar.por_que_no(self.b, año, t)
                escritas = 0 if no else len(self.b.hoja(año)[c].get(str(t)) or ())
                faltan, distintas = falta.get((año, t), (xs, []))
                no = no or (f"ese trimestre ya tiene {_cuantas(escritas, 'gasto sin factura escrito', 'gastos sin factura escritos')}" if faltan is None else "")
                de(año, t)[c] = {"n": cuantas(xs), "importe": _suma(x["base" if c == "ingresos" else "importe"] for x in xs), "no": no, "distintas": distintas, "cambiaria": bool(escritas),
                                 "retenido": round(sum((cantidad(x["retencion"] or "0") or 0) * (-1 if (cantidad(x.get("base") or "0") or 0) < 0 else 1) for x in xs), 2),
                                 "iva": round(sum(map(importar.cuota_de, xs)), 2) if c == "ingresos" else 0, "estaban": 0 if no else cuantas(xs) - cuantas(faltan),
                                 "quitan": quitan.get((año, t), [])}
        ya, por = {id(x): (dice, por_que) for x, _, dice, por_que, _ in del_libro.comparar(self.b, s["compras"]).values()} if s["compras"] else {}, {}
        for x in s["compras"]:
            por.setdefault(_cuando(x), []).append(x)
        for (año, t), xs in por.items():
            otras = [(x, *ya[id(x)]) for x in xs if id(x) in ya and ya[id(x)][0]]
            de(año, t)["compras"] = {"n": len(xs), "importe": round(sum(x["bases"] for x in xs), 2), "iva": round(sum(x["soportado"] for x in xs), 2), "estaban": sum(id(x) in ya for x in xs),
                                     "retenido": round(sum(retencion(x["datos"]) for x in xs), 2), "cambiaria": any(not por_que for _, _, por_que in otras),
                                     "distintas": [f"{x['datos']['emisor'] or x['nif']} {x['numero']}: {dice}" + (f" ({por_que})" if sustituir else "") for x, dice, por_que in otras
                                                   if por_que or not sustituir], "quitan": [],
                                     "no": "" if año in AÑOS else f"el año {año} no se puede llevar con este programa"}
        for (año, t), modelos in dicen.items():
            x = de(año, t)
            en_orden = sorted(modelos.items(), key=lambda y: (presentados.MODELOS.index(y[0][:3]), y[0]))
            x["modelos"] = [{"modelo": m[:3], "de": m[4:], "importe": _resultado(m[:3], c), "ya": ya} for m, (c, ya) in en_orden]
            if c := (modelos.get("303") or ({},))[0]:
                x["cuadre"] = self._cuadre(self._datos(como, [año])[año], c, s["ingresos"].get((año, t)), por.get((año, t)))
        for (año, t), hasta in self._con_el_siguiente(dicen).items():
            if (año, t) in filas:
                filas[año, t]["con"] = hasta
        return [filas[k] for k in sorted(filas)]

    def _con_el_siguiente(self, dicen):
        """{(año, trimestre): con cuál} de los que se darán por presentados porque lo está uno de después (`presentados.marcar`), y de los que no hay justificante."""
        from .cuentas import AÑOS

        cierres, sale = self.b.cierres, {}
        for año, hasta in {a: t for (a, t), suyos in sorted(dicen.items()) if a in AÑOS and any(not ya for _, ya in suyos.values())}.items():  # el último que se va a marcar
            sale |= {(año, q): hasta for q in range(inicio.primero(año, inicio.escrito(self.b)), hasta) if (año, q) not in dicen and q not in cierres.get(año, {})}
        return sale

    def _cuadre(self, datos, casillas, ventas, compras):
        """Si el IVA de los libros es el del 303 que se presentó: para ver antes de traerlo si falta algún libro o es de otro periodo."""
        if datos.get("regimen_iva") in (*SIN_303, "simplificado") or datos.get("criterio_caja") or not (ventas or compras):
            return ""
        propio = sum(x["propio"] for x in compras or ())
        pares = [("de las ventas", casillas.get("27", 0), ventas and round(sum(map(importar.cuota_de, ventas)), 2) + propio),
                 ("de las compras", casillas.get("45", 0), compras and sum(x["soportado"] if (p := del_libro.partes(x)[0]["iva"]) is None else x["soportado"] * p / 100 for x in compras))]
        mal = [f"{eur(suyo)} {que} en el 303 y {eur(round(libro, 2))} en el libro" for que, suyo, libro in pares if libro is not None and abs(suyo - libro) > max(1, abs(suyo) * .005)]
        return f"No cuadra el IVA: {_seguidos(mal)}." if mal else CUADRA

    def _avisos(self, s, trimestres, como, dicen):
        """Lo que conviene saber antes de traerlo: [{"texto", "enlace": dónde se arregla, o «», "gravedad": «revisa» u «ojo»}]."""
        from .cuentas import AÑOS

        a, años = [], sorted({x["año"] for x in trimestres if x["año"] in AÑOS and (x["ingresos"] or x["compras"] or x["otros"])})
        datos = self._datos(como, años)

        def di(texto, enlace="", gravedad="revisa"):
            a.append({"texto": texto, "enlace": enlace, "gravedad": gravedad})

        for x in self.ficheros:
            if x["que"] == "libro":
                notas = x["trae"]["notas"]
                for texto, _ in notas.no_entran(x["nombre"]):
                    di(texto)
                if x["trae"]["sin_compras"]:
                    di(f"Las compras de «{x['nombre']}» con número de factura ({notas.con_numero}) no se traen: {x['trae']['sin_compras']}.")
                for gravedad, texto in notas.dichas(x["nombre"]):
                    di(texto, gravedad=gravedad)
            de_otro = re.match(r"20\d\d([0-9A-Z]\d{7}[0-9A-Z])[A-Z]", x["nombre"])  # como se llama un libro en el formato de Hacienda
            if x["que"] == "libro" and de_otro and self.b.negocio["nif"] and de_otro[1] != solo_codigo_nif(self.b.negocio["nif"]):
                di(f"«{x['nombre']}» lleva en su nombre el NIF {de_otro[1]}, que no es el de este negocio: comprueba que es su libro.")
        for año in años:
            if any(k[2][:4] == str(año) for k in s["en_caja"]) and not datos[año].get("criterio_caja") and any(datos[año].values()):
                di(f"Ese libro va por el criterio de caja y en «Datos del año» de {año} no está dicho: ponlo antes de traerlo.", f"/trimestre#{año}/1")
        if s["dos_veces"]:
            di(f"Compras que el libro tiene dos veces: {_seguidos(s['dos_veces'])}. Aquí cada una entra una vez. Si en aquel programa se dedujeron dos, mira lo que se presentó. Si de verdad eran "
               "dos líneas iguales de la misma factura, corrige su base en «Facturas» cuando la hayas traído.")
        if s["distintas"]:
            di(f"Dos de los libros no dicen lo mismo de alguna factura, y se toma lo del que está antes en la lista: quita el que no valga. {_aparte(s['distintas'])}.")
        hechos = {}
        for (año, t), modelos in dicen.items():
            hechos.setdefault(año, {})[t] = {"externo": True} | {("130" if m == "131" else m): c for m, (c, _) in modelos.items() if " " not in m} | {
                "justificantes": dict.fromkeys(modelos, "")}
        abiertos = ["{modelo} del {t}T de {año}, hasta el ".format(**x["j"]) + fecha_escrita(ultimo.isoformat()) for x in self.ficheros
                    if x["que"] == "justificante" and not x["j"]["justificante"] and x["j"]["año"] in AÑOS and (ultimo := _ultimo_dia(x["j"])) >= date.today()]
        if abiertos:
            di(f"El fichero de una declaración es igual antes y después de presentarla, y aún hay plazo para {'esta' if len(abiertos) == 1 else 'estas'}: {_seguidos(abiertos)}. Al traerlo queda "
               "como presentado: déjalo solo si ya lo has presentado.")
        van = self._con_el_siguiente(dicen)
        for año in sorted({a for a, _ in van}):
            suyos = [q for a, q in sorted(van) if a == año]
            di(f"Con el {van[año, suyos[0]]}T de {año} se {'da por presentado' if len(suyos) == 1 else 'dan por presentados'} también {_seguidos([f'el {q}T' for q in suyos])}, "
               f"que {'va' if len(suyos) == 1 else 'van'} antes. Deja también su justificante: dice lo que se pagó y lo que quedó a compensar.", gravedad="ojo")
        for año in sorted(hechos):
            for _, texto in presentados.avisos_de_lo_que_se_arrastra(año, hechos[año], hechos.get(año - 1, {}).get(4)):
                di(texto)
            for t, c in sorted(hechos[año].items()):
                if (año, t) in s["otros"] and (texto := presentados.faltan_sueldos(año, t, sum(c.get("111", {}).get(x, 0) for x in ("02", "05")),
                                                                                  _suma(x["importe"] for x in s["otros"][año, t] if x["concepto"] == "G04"))):
                    di(texto)
        if s["aduana"]:
            di(f"Del IVA de la aduana ({_seguidos(s['aduana'])}) hace falta el documento de la importación (el DUA): déjalo en la carpeta y revísalo en «Facturas».")
        sociedad = any(d.get("forma") == "sociedad" for d in datos.values())
        if s["compras"] and not s["de_gastos"] and s["de_programa"]:  # el Excel que lleva cada uno no tiene otro del IRPF
            di("Has dejado el libro del IVA y no el de gastos. No dice de qué es cada compra, lo que se retiene ni los gastos sin factura (nóminas, seguros sociales…): "
               + ("tendrás que ponerlo al acabar." if sociedad else "deja aquí también el del IRPF (ingresos y gastos)."))
        elif (s["compras"] or s["ingresos"]) and not s["con_retencion"]:
            propio = all(not x["trae"]["notas"].de_programa for x in self.ficheros if x["que"] == "libro")
            di("Ningún libro dice lo que se retiene. Si te retienen tus clientes, o si pagas un alquiler o a profesionales con retención, "
               + ("ponlo en una columna («Retención») y vuelve a dejar el fichero." if propio else "deja aquí también el libro del IRPF."))
        if any(d.get("criterio_caja") for d in datos.values()) and not s["cobros"] and not s["pagos"]:
            di("Ningún libro dice cuándo se cobró y se pagó cada factura, y en el criterio de caja hace falta: escríbelo al acabar en «Cobros y pagos» y en la columna «Cobro».")
        return a

    # ------------------------------------------------------------ traerlo

    def traer(self, sustituir=False):
        """Lo guarda todo, con una copia antes. Lo que se ha hecho queda en `hecho`, para enseñarlo."""
        with self._turno:
            s = self._junto()
            como = self._como(s)
            if mal := self._no_puede_ser(como):
                raise presentados.NoSeEntiende(mal)
            nuevos, dicen = self._nuevos(s["j"], como)  # si algo no cuadra se dice aquí, antes de tocar nada
            # donde el IVA del libro es el que se presentó, lo que el libro da por no deducido sí se dedujo
            s["cuadran"] = {(x["año"], x["t"]) for x in self._trimestres(s, dicen, sustituir, como) if x["cuadre"] == CUADRA}
            copia = copias.hacer(self.b, "antes de traer lo de otro programa")
            try:
                hecho = self._traer(s, nuevos, sustituir, como)
            except BaseException:  # o todo o nada
                copias.volver(self.b, copia)
                raise
            self.antes = self.ficheros, self.dicho
            self.ficheros, self.dicho, self.hecho = [], {}, hecho | {"copia": copia}
            copias.hacer(self.b, "después de traer lo de otro programa")  # la de antes no lo lleva: si ese día se estropeaban los datos, se recuperaba la carpeta vacía
            return hecho

    def deshacer(self):
        """Todo como estaba antes de lo último que se ha traído, y los ficheros otra vez en la lista. Lo que se haya hecho después también se deshace (queda en la copia que se hace al volver)."""
        with self._turno:
            if not self.hecho or not self.hecho.get("copia"):
                raise ValueError("No hay nada que deshacer. En «Inicio» están las copias de los datos, por si quieres volver a una.")
            copias.volver(self.b, self.hecho["copia"])
            (self.ficheros, self.dicho), self.hecho, self.antes = self.antes, None, None

    def _traer(self, s, nuevos, sustituir, como=None):
        b, hecho, saltan = self.b, {"ingresos": 0, "otros": 0, "queda": []}, {}
        hecho["datos"] = self._poner_datos(s, como)
        hecho["otras"] = []  # las ventas que ya estaban escritas y en el libro dicen otra cosa
        hecho["quitadas"] = [x for c in ("ingresos", "otros") for xs in importar.las_que_se_quitan(b, s[c], c, s["con_retencion"]).values() for x in xs] if sustituir else []
        for c in ("ingresos", "otros"):
            hechos, saltados = importar.escribir(b, s[c], c, sustituir, hecho["otras"], s["con_retencion"])
            hecho[c] = sum(hechos.values())
            for (año, t), por in sorted(saltados.items()):
                por = ("que ya están escritas" if c == "ingresos" else "que ya están escritos") if por.startswith("ya tiene") else f"porque {por}"
                saltan.setdefault((año, c, por), []).append(f"{t}T")
        hecho["saltados"] = [f"{'las ventas' if c == 'ingresos' else 'los gastos sin factura'} del {_seguidos(ts)} de {año}, {por}" for (año, c, por), ts in saltan.items()]
        m = del_libro.meter(b, s["compras"], ", ".join(s["libros"]), sustituir) if s["compras"] else {}
        hecho |= {k: len(m.get(k, ())) for k in ("traidas", "confirmadas", "cambiadas")} | {k: m.get(k, 0) for k in ("estaban", "apartadas", "fuera")} | {
            k: m.get(k, []) for k in ("distintas", "sobran")}
        hecho["cambiaria"] = not sustituir and bool(hecho["otras"] or m.get("cambiables"))
        if s["pagos"]:
            del_libro.poner_pagos(b, s["compras"], s["pagos"])
        hecho["bienes"] = libro_bienes.traer(b, s["bienes"]) if s["bienes"] else 0
        tratos = [del_libro.poner_tratos(b, año, s["compras"]) for año in sorted({_cuando(x)[0] for x in s["compras"]})]
        hecho["tipos"], hecho["partes"] = sum(x["tipos"] for x in tratos), sorted({y for x in tratos for y in x["partes"]})
        hecho["trimestres"] = [f"{t}T de {año}" + (f" ({_seguidos(modelos)})" if modelos else "") for año, t, modelos in presentados.marcar(b, nuevos)]
        hecho["retenido"] = self._del_111(nuevos)
        self._en_lo_presentado(s["compras"])
        hecho["documentos"] = del_libro.enganchar(b)
        hecho["aparte"] = [texto for x in self.ficheros if x["que"] == "libro" and (x["trae"]["notas"].fuera or x["trae"]["notas"].repetidas)
                           for texto in x["trae"]["notas"].no_cuentan(x["nombre"])]
        b.repasar()
        hecho["queda"], hecho["contado"] = self._queda(s, tratos), contado(hecho)
        return hecho

    def _poner_datos(self, s, como):
        """Cómo es el negocio y la actividad que dicen los libros, en los «Datos del año» de los que no tienen nada escrito. Dicho, o «»."""
        from .cuentas import _turno
        from .libros import actividad

        datos, suya = {c: x for c, x in (como or {"datos": {}})["datos"].items() if x}, _la_actividad(s)
        if como and suya:
            epigrafe, act = suya
            de_la_tabla, duda = actividad(epigrafe.replace(".", ""))
            datos |= {"epigrafe": epigrafe} | ({} if act == de_la_tabla and not duda else {"actividad": act})  # la que la tabla de Hacienda no da sola
        if not datos:
            return ""
        for año in como["años"]:
            with _turno, self.b.turno():
                hoja = self.b.hoja(año)
                self.b.guardar_hoja(año, hoja | {"datos": hoja["datos"] | datos, "version": hoja["version"] + 1})
        return f"{_seguidos(como['años'])}: {como_es(como)}"

    def _del_111(self, justificantes):
        """Lo retenido en las nóminas de cada trimestre, que muchos libros no lo dicen: con una sola persona en el 111 que se presentó y las mismas nóminas en el libro,
        es lo de ese 111. Con varias no se sabe lo de cada una. Devuelve en cuántas se ha puesto."""
        from .cuentas import _turno

        puestas = 0
        for j in justificantes:
            personas, pagado, retenido = (j["casillas"].get(c) or 0 for c in ("01", "02", "03"))
            if j["modelo"] != "111" or personas != 1 or not retenido:
                continue
            with _turno, self.b.turno():
                hoja = self.b.hoja(j["año"])
                nominas = [x for x in hoja["otros"].get(str(j["t"]), []) if x["concepto"] == "G04"]
                if any(x["retencion"] for x in nominas) or abs(sum(cantidad(x["importe"]) or 0 for x in nominas) - pagado) > .02:
                    continue
                queda = retenido
                for x in nominas:
                    suya = round(retenido * cantidad(x["importe"]) / pagado, 2) if x is not nominas[-1] else queda
                    x["retencion"], queda = f"{suya:.2f}".replace(".", ","), round(queda - suya, 2)
                self.b.guardar_hoja(j["año"], hoja | {"version": hoja["version"] + 1})
                puestas += len(nominas)
        return puestas

    def _en_lo_presentado(self, compras):
        """Qué compras iban en cada trimestre presentado con otro programa: las que el libro registró en él."""
        filas = [x | {"registro": x["registro"] or x["documento"]} for x in compras]
        for año, ts in self.b.cierres.items():
            suyas = [x for x in filas if x["registro"][:4] == str(año)]
            if suyas and any(c.get("externo") for c in ts.values()):
                presentados.incluidas(self.b, Path(suyas[0].get("libro") or "libro"), año, suyas)
        self._sin_declarar(compras)

    def _sin_declarar(self, compras):
        """Las que llegaron con los cuatro trimestres de su año ya presentados: ese libro cuenta su gasto y no su IVA, que se deduce en el primero que quede
        abierto (`tardias`). Dadas por incluidas, el resumen del año no sería la suma de los 303 presentados."""
        from .cuentas import _turno

        por = {}
        for x in compras:
            if x["sin_declarar"] and x.get("id"):
                por.setdefault(int(x["documento"][:4]), set()).add(x["id"])
        for año, ids in por.items():
            with _turno, self.b.turno():
                cierres = self.b.cierres
                ts = cierres.get(año, {})
                if len(ts) < 4 or not all(c.get("externo") for c in ts.values()):
                    continue
                for c in ts.values():
                    c["facturas"] = [i for i in c["facturas"] if i not in ids]
                self.b.cierres, hoja = cierres, self.b.hoja(año)
                self.b.guardar_hoja(año, hoja | {"tardias": dict.fromkeys(ids, "si") | (hoja.get("tardias") or {}), "version": hoja["version"] + 1})

    def _queda(self, s, tratos):
        """Lo que hay que hacer después, que el libro no lo da."""
        from .apuntes import proveedor
        from .cuentas import AÑOS, preparar

        q = []

        def di(texto, enlace):
            q.append({"texto": texto, "enlace": enlace})

        def donde(xs):  # el trimestre de la primera
            return "/trimestre#{}/{}".format(*min(xs)) if xs else "/trimestre"

        for x in self.ficheros:  # lo que no ha entrado: con el fichero ya quitado de la lista, no quedaba rastro
            if x["que"] == "libro":
                for texto, fila in x["trae"]["notas"].no_entran(x["nombre"]):
                    dia = fila["dia"] if fila["dia"] and int(fila["dia"][:4]) in AÑOS else ""
                    di(texto, "/#anadir" if fila["de"] == "compras" else donde({del_libro._trimestre(dia)}) + f"/{fila['de']}" if dia else "/trimestre")
                if x["trae"]["sin_compras"]:
                    di(f"Las compras de «{x['nombre']}» con número de factura ({x['trae']['notas'].con_numero}) no se han traído: {x['trae']['sin_compras']}.", "/venir")

        for año in sorted(a for a, ts in self.b.cierres.items() if a in AÑOS and any(c.get("externo") for c in ts.values())):
            p = preparar(self.b, año, 4)
            otras = [x for x in p["por_corregir"] if x["clase"] == "externo" and abs(x["era"] - x["es"]) >= 1]  # unos céntimos, del redondeo
            if otras:
                dichas = [presentados.distinto(x, año) for x in otras]
                di(f"No sale igual que lo presentado: {_seguidos(dichas, 6)}. " + (
                    "En el 130, la diferencia es justo la de los gastos de difícil justificación: si el negocio va por estimación directa normal, dilo en «Datos del año»."
                    if _es_la_normal(p, otras) else "Para seguir vale lo presentado; mira si falta algo."), f"/trimestre#{año}/{otras[0]['t']}")
            siguiente = max(p["hecho"], default=0) + 1
            if sin := presentados.sin_su_130(p, siguiente) if siguiente < 5 else ():  # con el año entero presentado no hay ninguno que lo reste: el siguiente empieza de cero
                di(f"Falta el 130 del {_seguidos([f'{q}T' for q, _ in sin])} de {año}: el siguiente resta {eur(round(sum(n for _, n in sin), 2))}, lo que sale aquí. Si se pagó otra cosa, deja "
                   "también su justificante; si no había que presentarlo, dilo en «Datos del año», en «Pago a cuenta de la renta».", f"/trimestre#{año}/{siguiente}")
        for año in sorted({_cuando(x)[0] for x in s["compras"]} | {k[0] for k in s["ingresos"]} | {j["año"] for j in s["j"]}):
            h = self.b.hoja(año)
            if h["datos"].get("metodo_irpf") == "modulos" and not (h.get("modulos") or {}).get("enero"):
                di(f"Escribe en «Datos del año» de {año}, en «Módulos», la actividad y sus unidades (personas, potencia, mesas…): de ahí salen el 131 y el 303, y los libros no las llevan.",
                   f"/trimestre#{año}/1")
            if h["datos"].get("forma") == "atribucion" and not h.get("participes"):
                di(f"Escribe en «Datos del año» de {año} quiénes forman la comunidad y con qué parte: cada uno presenta su 130.", f"/trimestre#{año}/1")
        sin_clase, dichos = {}, {a: self.b.hoja(a)["tratos"] for a in {_cuando(x)[0] for x in s["compras"]} & {*AÑOS}}
        for x in s["compras"]:
            if (cuando := _cuando(x))[0] in dichos and not x["inversion"] and not x["dua"] and not (dichos[cuando[0]].get(proveedor(x["datos"])) or {}).get("concepto"):
                sin_clase.setdefault(x["datos"]["emisor"] or x["nif"], cuando)
        if sin_clase:
            di(f"Di en «Tipo de gasto» de qué es lo que compras a {_seguidos(sin_clase)}: el libro no lo dice.", donde({*sin_clase.values()}) + "/tratos")
        if s["aduana"]:
            di(f"Deja en la carpeta los documentos de la aduana (DUA) de {_seguidos(s['aduana'])}.", "/")
        if prorrata := next((x["prorrata"] for x in tratos if x["prorrata"]), 0):
            di(f"Ese libro deduce el {coma(prorrata)} % del IVA de todo: es la prorrata. Ponla en «Datos del año».", donde({_cuando(x) for x in s["compras"]}))
        if s["amortizacion"] and not s["bienes"]:
            di("Da de alta en «Año» los bienes que se van amortizando (máquinas, muebles, el coche…): ese libro lleva su amortización y no dice cuáles son. Sin ellos, la renta y "
               "su pago a cuenta salen más altos.", "/anual")
        dudan = [(_cuando(x), n) for x in s["compras"] if (n := del_libro.partes(x)[1]) and _cuando(x) not in s["cuadran"]]
        if (sin := round(sum(n for _, n in dudan), 2)) >= 1:
            di(f"El libro da {eur(sin)} de IVA como no deducibles sin decir por qué, y aquí se deducen. Si alguna compra no se dedujo, pon «0» en su «IVA %», en «Tipo de gasto».",
               donde({c for c, _ in dudan}))
        if s["sin_cobrar"]:
            di(f"Pon cuándo se cobran, en su «Cobro», las ventas que ese libro no da por cobradas: {_seguidos(s['sin_cobrar'])}. Ahora llevan el último día en que hay que "
               "declarar su IVA (criterio de caja).", donde(set(s["ingresos"])))
        nominas = [((a, int(t)), x) for a in {k[0] for k in s["otros"]} for t, xs in self.b.hoja(a)["otros"].items() for x in xs if x["concepto"] == "G04" and (a, int(t)) in s["otros"]]
        if sin_nif := {k: sum(not x["nif"] for q, x in nominas if q == k) for k, x in nominas if not x["nif"]}:
            di(f"Pon en cada nómina, en «Gastos sin factura», el NIF de quien la cobra{'' if any(x['retencion'] for _, x in nominas) else ' y lo que se le retuvo'} "
               f"({_cuantas(sum(sin_nif.values()), 'línea', 'líneas')}): ese libro no lo dice, y lo piden el 111 y el 190.", donde(set(sin_nif)))
        with self.b._db() as db:
            n = len(del_libro.sin_papel(db))
        if n:
            di(f"Deja en la carpeta los PDF o las fotos de las compras traídas ({n} sin su documento). Cada uno se pone con la suya; no entran dos veces.", "/")
        return q


def _es_la_normal(p, otras):
    """Si los 130 presentados salen distintos solo por los gastos de difícil justificación, que en la estimación directa normal no hay."""
    suyos = [(x, p["modelos"][x["t"] - 1][1]) for x in otras if x["que"] == "130"]
    return bool(suyos) and not p["datos"]["normal"] and all(m["dificil"] and abs(x["era"] - x["es"] - m["dificil"] * m.pct / 100) < .05 for x, m in suyos)


DICHO = {"forma": {"": "autónomo", "sociedad": "sociedad", "atribucion": "comunidad de bienes o sociedad civil"},
         "regimen_iva": {"": "régimen general del IVA", "recargo": "recargo de equivalencia", "simplificado": "régimen simplificado del IVA", "exento": "exento de IVA",
                         "agricola": "régimen especial de la agricultura, la ganadería y la pesca"},
         "metodo_irpf": {"": "estimación directa simplificada", "normal": "estimación directa normal", "modulos": "módulos"}}


def como_es(como):
    """Cómo es el negocio, dicho de seguido: «epígrafe 836, profesional; autónomo; exento de IVA; estimación directa simplificada»."""
    d = como["datos"]
    que = [como["actividad"], *(DICHO[c][d[c]] for c in DICHO if c != "metodo_irpf" or d["forma"] != "sociedad"), "criterio de caja" if d["criterio_caja"] else ""]
    return "; ".join(x for x in que if x)


def contado(h):
    """Lo hecho, en frases: para la pantalla y para la orden."""
    a = [f"Puesto en «Datos del año» de {h['datos']}."] if h["datos"] else []
    apuntado = [_cuantas(h[k], *como) for k, como in (("ingresos", ("línea de ventas", "líneas de ventas")), ("otros", ("gasto sin factura", "gastos sin factura"))) if h[k]]
    if apuntado:
        a.append(f"Apuntado: {_seguidos(apuntado)}.")
    if h["traidas"]:
        a.append(f"{_cuantas(h['traidas'], 'compra traída', 'compras traídas')} del libro.")
    if h["estaban"]:
        a.append(f"{_cuantas(h['estaban'], 'compra ya estaba', 'compras ya estaban')} en la carpeta" + (
            f"; {_cuantas(h['confirmadas'], 'esperaba a que la miraras y es igual que en el libro: queda aprobada', 'esperaban a que las miraras y son iguales que en el libro: quedan aprobadas')}"
            if h["confirmadas"] else "") + (f"; {_cuantas(h['cambiadas'], 'lleva ahora lo que dice este libro', 'llevan ahora lo que dice este libro')}" if h["cambiadas"] else "") + ".")
    if h["distintas"]:
        a.append(f"No {'dice lo mismo' if len(h['distintas']) == 1 else 'dicen lo mismo'} aquí y en el libro, y se {'queda' if len(h['distintas']) == 1 else 'quedan'} como "
                 f"{'está' if len(h['distintas']) == 1 else 'están'}: {_aparte(h['distintas'])}.")
    if h["otras"]:
        a.append(f"{_cuantas(len(h['otras']), 'venta que ya estaba escrita dice', 'ventas que ya estaban escritas dicen')} otra cosa en el libro, y se {'queda' if len(h['otras']) == 1 else 'quedan'} "
                 f"como {'está' if len(h['otras']) == 1 else 'están'}: {_aparte(h['otras'])}.")
    if h["quitadas"]:
        a.append(f"Se {'ha quitado' if len(h['quitadas']) == 1 else 'han quitado'} de lo que estaba escrito, porque no {'está' if len(h['quitadas']) == 1 else 'están'} en el libro: {_aparte(h['quitadas'])}.")
    if h["sobran"]:
        una = len(h["sobran"]) == 1
        a.append(f"{_cuantas(len(h['sobran']), 'compra que vino de otro libro no está en este, y se queda', 'compras que vinieron de otro libro no están en este, y se quedan')}: {_aparte(h['sobran'])}. "
                 f"Si {'sobra, apártala' if una else 'sobran, apártalas'} en «Facturas».")
    if h["cambiaria"]:
        a.append("Si vale lo del libro, vuelve a dejarlo y marca «Cambiar lo que ya hay por lo de estos libros».")
    if h["apartadas"]:
        a.append(f"{_cuantas(h['apartadas'], 'compra del libro no se trae: la', 'compras del libro no se traen: las')} apartaste tú.")
    a += h["aparte"]
    if h["fuera"]:
        a.append(f"{_cuantas(h['fuera'], 'compra es de un año que', 'compras son de años que')} este programa no lleva: {'no se trae' if h['fuera'] == 1 else 'no se traen'}.")
    if h["tipos"]:
        parte = f"; se cuenta solo una parte de lo de {_seguidos(h['partes'])}, como en el libro" if h["partes"] else ""
        a.append(f"{_cuantas(h['tipos'], 'proveedor', 'proveedores')} con su tipo de gasto{parte}.")
    if h["bienes"]:
        a.append(f"{_cuantas(h['bienes'], 'bien dado', 'bienes dados')} de alta en «Año».")
    if h["trimestres"]:
        a.append(f"Dado por presentado: {_seguidos(h['trimestres'])}.")
    if h["retenido"]:
        a.append(f"Lo retenido en {_cuantas(h['retenido'], 'nómina', 'nóminas')}, que el libro no decía, puesto como en el 111 que se presentó.")
    if h["documentos"]:
        a.append(f"{_cuantas(h['documentos'], 'PDF de la carpeta puesto con su compra', 'PDF de la carpeta puestos cada uno con su compra')}.")
    if h["saltados"]:
        a.append(f"No se han tocado {'; ni '.join(h['saltados'])}.")
    return a or ["No había nada nuevo que traer."]


def _cuando(x):
    """(año, trimestre) en que la registró aquel programa o, si no lo dice, el de su fecha."""
    dia = x["registro"] or x["documento"]
    return int(dia[:4]), (int(dia[5:7]) + 2) // 3


def _suma(xs):
    return round(sum(cantidad(str(x)) or 0 for x in xs), 2)
