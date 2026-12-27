"""Lo que ya se sabe de cada proveedor por las facturas que una persona dio por buenas.

Un proveedor nuevo se revisa una vez; desde entonces su NIF y la forma de sus números sirven para confirmar."""
import re
from collections import Counter
from difflib import SequenceMatcher

from .banco import FORMAS, UNEN, palabras, partir
from .importes import nif_valido, solo_codigo_nif


def forma(numero):
    """'7.B3.0145006789' → '9.A9.9999999999'"""
    return re.sub(r"[^\W\d_]", "A", re.sub(r"\d", "9", str(numero).strip().upper()))


def _nombre(n):
    return re.sub(r"[^A-Z0-9]+", "", re.sub(r"\b(S\.?\s?[LA]\.?U?\.?|S\.?C\.?P\.?)\s*$", "", str(n).strip().upper()))


def mismo_nombre(uno, otro):
    """Si es el mismo nombre, con la forma de la sociedad o sin ella y lleve los signos que lleve."""
    return _nombre(uno) == _nombre(otro)


def _propias(nombre):
    """Las palabras de un nombre, sin la forma de la sociedad ni las que unen."""
    return [x for x in palabras(re.sub(r"\(NIF [^)]*\)", "", str(nombre))) if x not in FORMAS and x not in UNEN]


def se_parecen(uno, otro):
    """Si dos nombres pueden ser de la misma empresa: uno está entero en el otro (a medias, o con la dirección detrás) o son casi iguales, con alguna letra mal leída."""
    a, b = _propias(uno), _propias(otro)
    return bool(a and b) and ({*a} <= {*b} or {*b} <= {*a} or SequenceMatcher(None, "".join(a), "".join(b)).ratio() >= .85)


def nombra(texto, nombre):
    """Si en ese texto está ese nombre: sus palabras, seguidas."""
    suyas = _propias(nombre)
    todas = [x for x in partir(texto) if x not in FORMAS and x not in UNEN] if suyas else []
    return any(todas[i:i + len(suyas)] == suyas for i, x in enumerate(todas) if x == suyas[0])


def es_el_propio(emisor, propio):
    """Si de proveedor se ha puesto el nombre del negocio, que también sale en la factura. Entero o casi: «José García Pérez» no es «José García
    López», ni «García» a secas es nadie."""
    a, b = ({*_propias(v)} for v in (emisor, propio))
    return bool(a and b) and (a == b or min(len(a), len(b)) > 1 and (a <= b or b <= a))


# Letras que en un escaneo se leen como cifras
PARECIDAS = str.maketrans("QOIBS", "00185")


class Fichas:
    def __init__(self):
        self.nombres, self.formas, self.letras, self.escritos, self.ultimas = {}, {}, {}, {}, {}
        self._en_las_de = {}  # nombre: los NIF en cuyas facturas sale. Con cada decisión se vuelven a mirar todas las pendientes, y las de un proveedor preguntan lo mismo

    def aprender(self, d, texto=""):
        """De una factura aprobada: sus datos y el texto de la factura. Las más nuevas, primero."""
        nif = solo_codigo_nif(d["nif_emisor"])
        if nif:
            self.nombres.setdefault(nif, Counter())[_nombre(d["emisor"])] += 1
            self.escritos.setdefault(nif, Counter())[str(d["emisor"]).strip()] += 1
            self.formas.setdefault(nif, Counter())[forma(d["numero_factura"])] += 1
            self.letras.setdefault(nif, set()).add(re.sub(r"\d", "9", str(d["numero_factura"]).strip().upper()))
            if texto and len(ultimas := self.ultimas.setdefault(nif, [])) < 3:
                ultimas.append((d, texto))
                self._en_las_de.clear()

    def conoce(self, nif):
        return solo_codigo_nif(nif) in self.nombres

    def tambien(self, nif, duda):
        """Si alguna de las últimas aprobadas de ese proveedor daba la misma duda, que ya resolvió una persona: hay quien solo pone la fecha junto a
        «albarán», y sus facturas no se pueden parar todas. `duda`: función de (datos, texto)."""
        return any(duda(d, t) for d, t in self.ultimas.get(solo_codigo_nif(nif), ()))

    def se_llama(self, nif, nombre):
        return _nombre(nombre) in self.nombres.get(solo_codigo_nif(nif), ())

    def otro_nombre(self, nif, nombre):
        """Con qué nombre se han aprobado las facturas de ese NIF, si el leído es de otra empresa que sale en la factura: quien la trae, quien guarda los datos, el propio negocio
        con el nombre de su rótulo. «» si es el suyo o se le parece. O está mal el nombre o lo está el NIF, y no se sabe cuál: lo dice una persona, y desde entonces también es suyo."""
        suyos = self.escritos.get(solo_codigo_nif(nif), Counter())
        return "" if self.se_llama(nif, nombre) or any(se_parecen(nombre, x) for x in suyos) else next((x for x, _ in suyos.most_common(1)), "")

    def puede_ser_suyo(self, nif, nombre, texto):
        """Si ese otro nombre puede ser de quien siempre ha firmado con otro (el suyo y el de su tienda): el de siempre no está en la factura y el leído no sale en las de nadie más."""
        nif = solo_codigo_nif(nif)
        if any(nombra(texto, x) for x in self.escritos.get(nif, ())):
            return False
        if nombre not in self._en_las_de:
            self._en_las_de[nombre] = {k for k, u in self.ultimas.items() if any(nombra(t, nombre) for _, t in u)}
        return not self._en_las_de[nombre] - {nif}

    def otro_nif(self, nif, nombre):
        """El NIF con que se han aprobado las facturas de quien se llama así, si el leído no es de nadie que se conozca: puede ser el de quien la trae, con el suyo solo en el logotipo.
        «» si ya se le conocen varios (las tiendas de una cadena)."""
        suyos = [k for k, n in self.nombres.items() if _nombre(nombre) in n] if _nombre(nombre) and not self.conoce(nif) else []
        return suyos[0] if len(suyos) == 1 else ""

    def forma_habitual(self, nif, numero):
        return forma(numero) in self.formas.get(solo_codigo_nif(nif), ())

    def siempre_igual(self, nif):
        """Si ya hay tres facturas y todas numeran igual, un número distinto es raro."""
        formas = self.formas.get(solo_codigo_nif(nif), {})
        return len(formas) == 1 and sum(formas.values()) >= 3

    def completar(self, d, propio=""):
        """Arregla con lo ya sabido del proveedor el NIF, las letras del número que se han leído como cifras y el nombre que falta (o que es el
        del negocio, `propio`)."""
        d = self._completar_nif(d)
        nif = solo_codigo_nif(d["nif_emisor"])
        if nif in self.escritos and not self.se_llama(nif, d["emisor"]) and (not str(d["emisor"]).strip() or es_el_propio(d["emisor"], propio)):
            d = {**d, "emisor": self.escritos[nif].most_common(1)[0][0]}
        return {**d, "numero_factura": self._completar_numero(nif, str(d["numero_factura"]).strip())}

    def _completar_numero(self, nif, numero):
        """«7.83.0145» → «7.B3.0145» si ese proveedor siempre ha puesto una B ahí."""
        letras = self.letras.get(nif, set())
        if len(letras) != 1:
            return numero
        (habitual,) = letras
        leido = numero.upper()
        if len(habitual) != len(leido) or not all(
                h == n or (h == "9" and n.isdigit()) or h.translate(PARECIDAS) == n for h, n in zip(habitual, leido)):
            return numero
        return "".join(n if h == "9" else h for h, n in zip(habitual, leido))

    def _completar_nif(self, d):
        """Arregla un NIF mal leído o que falta si es, sin duda, el de un proveedor conocido."""
        nif = solo_codigo_nif(d["nif_emisor"])
        if self.conoce(nif) or nif_valido(nif):
            return d
        # cambiar una sola cifra de un NIF bueno siempre rompe su dígito de control
        casi = [k for k in self.nombres if len(k) == len(nif) and sum(a != b for a, b in zip(k, nif)) == 1]
        iguales = casi or [k for k, n in self.nombres.items() if not nif and _nombre(d["emisor"]) in n]
        return {**d, "nif_emisor": iguales[0]} if len(iguales) == 1 else d
