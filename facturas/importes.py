"""Importes, números de factura y NIF tal como aparecen en facturas españolas."""
import math
import re
from functools import lru_cache

DEMASIADO = 10**12  # un billón: lo que llega ahí no es un importe (y en la AEAT no cabe), sino una tecla que se quedó pulsada
_IMPORTE = re.compile(r"(?<![\d.,])-?\d{1,3}(?:,\d{3})+\.\d{2}(?!\d)|(?<![\d.,])-?\d{1,3}(?:[. ]\d{3})*,\d{2,4}(?!\d)|(?<![\d.,])-?\d+[.,]\d{2,4}(?![\d.,]*\d)")


def importe(v, decimales=2):
    """'1.234,56 €' → 1234.56; None si no es un importe."""
    if isinstance(v, (int, float)):
        return redondo(float(v), decimales) if abs(v) < DEMASIADO else None  # tampoco NaN, que no es menor que nada
    s = re.sub(r"[€\s]|EUR", "", str(v or ""))
    if "," in s and s.rfind(",") > s.rfind("."):
        s = s.replace(".", "").replace(",", ".")
    else:
        s = s.replace(",", "")  # 1,208.04
    try:
        return redondo(float(s), decimales) if s.isascii() and abs(float(s)) < DEMASIADO else None
    except ValueError:
        return None


def cantidad(v, decimales=2):
    """Lo que escribe una persona en una casilla. «1.100» son mil cien, lleve o no «€» detrás, y «0.500» es medio (un cero delante no
    es de millares). Un número (de un Excel, o del agente) es ese número, tenga los decimales que tenga: «1.234» escrito son mil
    doscientos treinta y cuatro, pero el número 1,234 no. None si no se entiende (vacío es 0). `decimales`: con cuántos se queda (un
    precio o una cantidad pueden llevar más de dos)."""
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return importe(v, decimales)
    s = str(v if v is not None else "").strip()
    if not s:
        return 0
    if not re.fullmatch(r"-?(?=[., ]*\d)[\d., ]+(€|EUR)?", s, re.ASCII):  # buscando la cifra en medio, cien mil seguidas en una casilla del extracto de un cliente paraban el portal horas
        return None
    s = re.sub(r"(€|EUR)$", "", s).rstrip()
    if re.fullmatch(r"-?(?!0\.)\d{1,3}(\.\d{3})+", s):
        s = s.replace(".", "")
    return importe(s, decimales)


def iban_valido(iban):
    """Si es un IBAN con sus dígitos de control buenos (ISO 13616: resto 1 al dividir entre 97)."""
    i = re.sub(r"\s", "", iban or "").upper()
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{10,30}", i):
        return False
    n = int("".join(str(int(c, 36)) for c in i[4:] + i[:4]))
    return n % 97 == 1


def eur(n):
    """1234.5 → «1.234,50 €»: como se escribe aquí un importe en un aviso, en un Excel o en la terminal. Un cero nunca lleva signo."""
    return f"{round(float(n), 2) + 0.0:,.2f}".translate(str.maketrans(",.", ".,")) + " €"


def coma(n):
    """5.2 → «5,2» y 21.0 → «21»: un tanto por ciento o unas unidades, para leerlos."""
    return f"{n:g}".replace(".", ",")


def redondo(x, decimales=2):
    """Al decimal más próximo; la mitad justa, hacia arriba en valor absoluto (como se redondea el euro: art. 11 de la Ley 46/1998).
    `round` manda la mitad justa al par y mira el número como está guardado, en binario: 10,25 al 10 % es 1,025 y le sale 1,02, y
    1.250 × 0,0825 = 103,125 se le queda en 103,12. Aquí son 1,03 y 103,13, como en una calculadora y como lo hacen las pantallas
    (`redondo` en comun.js, que tiene que dar lo mismo: una prueba los cruza con node)."""
    k = 10 ** decimales
    n = round(x * k, 6)  # quita el ruido del binario: 102,49999999999999 es 102,5
    return (math.floor(n + 0.5) if n >= 0 else -math.floor(-n + 0.5)) / k


def centimos(x):
    """`redondo` al céntimo: el de los importes que calcula el programa al emitir una factura."""
    return redondo(x, 2)


def importe_linea(l):
    """Lo que suma una línea de una factura emitida: el importe guardado con ella o, en las de antes de guardarlo, cantidad por precio
    como se calculó entonces."""
    return l["importe"] if "importe" in l else round(l["cantidad"] * l["precio"], 2)


@lru_cache(maxsize=2048)  # con cada decisión se vuelve a mirar todo lo que nadie ha decidido: los textos no cambian
def importes(texto):
    return frozenset(v for v in (importe(m) for m in _IMPORTE.findall(texto)) if v is not None)


def _letras_y_cifras(s):
    return re.sub(r"[^A-Z0-9]+", "", s.upper())


# Los números y los NIF se comparan todos con todos (¿está repetida?), con cada decisión: los cortos se recuerdan; los textos enteros, no
_de_un_codigo = lru_cache(maxsize=1 << 15)(_letras_y_cifras)


def solo_codigo(s):
    """Para comparar números de factura: sin signos, espacios ni ceros a la izquierda."""
    s = str(s or "")
    return (_de_un_codigo(s) if len(s) < 80 else _letras_y_cifras(s)).lstrip("0")


def nif_valido(nif):
    n = re.sub(r"[^A-Z0-9]+", "", str(nif or "").upper())
    n = n[2:] if n.startswith("ES") and len(n) == 11 else n
    letras = "TRWAGMYFPDXBNJZSQVHLCKE"
    if re.fullmatch(r"\d{8}[A-Z]", n):
        return letras[int(n[:8]) % 23] == n[8]
    if re.fullmatch(r"[XYZ]\d{7}[A-Z]", n):
        return letras[int(str("XYZ".index(n[0])) + n[1:8]) % 23] == n[8]
    if re.fullmatch(r"[A-HJNP-SUVW]\d{7}[0-9A-J]", n):
        pares = sum(int(d) for d in n[2:8:2])
        impares = sum(sum(divmod(2 * int(d), 10)) for d in n[1:8:2])
        c = (10 - (pares + impares) % 10) % 10
        return n[8] in (str(c), "JABCDEFGHI"[c])
    return False


def nif_ue(nif):
    """(país, número) de un NIF de otro país de la UE, o None si no lo parece."""
    n = re.sub(r"[^A-Z0-9]+", "", str(nif or "").upper())
    if not re.fullmatch(r"[A-Z]{2}[A-Z0-9]{2,15}", n) or n[:2] == "ES":
        return None
    return ("EL" if n[:2] == "GR" else n[:2]), n[2:]


def nif_extranjero(nif):
    """IVA intracomunitario de otro país: solo se comprueba la forma."""
    n = re.sub(r"[^A-Z0-9]+", "", str(nif or "").upper())
    return bool(re.fullmatch(r"(AT|BE|BG|CY|CZ|DE|DK|EE|EL|FI|FR|HR|HU|IE|IT|LT|LU|LV|MT|NL|PL|PT|RO|SE|SI|SK)(?=.*\d{6})[A-Z0-9]{8,12}", n))


# Forma del número de IVA de cada país de la UE (sin el prefijo), como la comprueba VIES
FORMA_IVA_UE = {
    "AT": r"U\d{8}", "BE": r"[01]\d{9}", "BG": r"\d{9,10}", "CY": r"\d{8}[A-Z]", "CZ": r"\d{8,10}", "DE": r"\d{9}", "DK": r"\d{8}",
    "EE": r"\d{9}", "EL": r"\d{9}", "FI": r"\d{8}", "FR": r"[0-9A-HJ-NP-Z]{2}\d{9}", "HR": r"\d{11}", "HU": r"\d{8}", "IE": r"\d{7}[A-W][A-I]?|\d[A-Z+*]\d{5}[A-W]",
    "IT": r"\d{11}", "LT": r"\d{9}|\d{12}", "LU": r"\d{8}", "LV": r"\d{11}", "MT": r"\d{8}", "NL": r"\d{9}B\d{2}", "PL": r"\d{10}", "PT": r"\d{9}",
    "RO": r"[1-9]\d{1,9}", "SE": r"\d{10}01", "SI": r"\d{8}", "SK": r"\d{10}",
}


def iva_ue_valido(nif):
    """Número de IVA de otro país de la UE, con su prefijo («FR11123456782»): la forma de su país y, donde se sabe, el dígito de control.
    Hacienda rechaza el registro VERI*FACTU de una factura con uno que no cuadra."""
    n = re.sub(r"[^A-Z0-9+*]", "", str(nif or "").upper())
    pais, resto = n[:2], n[2:]
    if pais == "GR":
        pais = "EL"
    if pais not in FORMA_IVA_UE or not re.fullmatch(FORMA_IVA_UE[pais], resto):
        return False
    if pais == "FR" and resto[:2].isdigit():
        return int(resto[:2]) == (12 + 3 * (int(resto[2:]) % 97)) % 97
    if pais == "BE":
        return 97 - int(resto[:8]) % 97 == int(resto[8:])
    if pais == "PT":
        c = 11 - sum(int(d) * (9 - i) for i, d in enumerate(resto[:8])) % 11
        return (0 if c >= 10 else c) == int(resto[8])
    if pais == "IT":  # 7 cifras del contribuyente (no todas cero), 3 de la oficina (001-100, 120, 121, 888 o 999) y la de control
        if resto[:7] == "0000000" or not ("001" <= resto[7:10] <= "100" or resto[7:10] in ("120", "121", "888", "999")):
            return False
        t = sum(int(d) if i % 2 == 0 else sum(divmod(2 * int(d), 10)) for i, d in enumerate(resto[:10]))
        return (10 - t % 10) % 10 == int(resto[10])
    if pais == "DE":
        p = 10
        for d in resto[:8]:
            p = (2 * ((int(d) + p) % 10 or 10)) % 11
        return (11 - p) % 10 == int(resto[8])
    return True


_NIF = re.compile(r"(?<![A-Z0-9])(?:ES[- ]?)?((?:\d[\d.]{7,9}|[A-Z][- ]?\d[\d.]{6,8})[- ]?[0-9A-Z])(?![A-Z0-9])")


def nifs(texto):
    """NIF válidos impresos, sin repetir."""
    return list(dict.fromkeys(n for n in (solo_codigo_nif(m) for m in _NIF.findall(texto.upper())) if nif_valido(n)))


def solo_codigo_nif(n):
    n = str(n or "")
    n = _de_un_codigo(n) if len(n) < 80 else _letras_y_cifras(n)
    return n[2:] if n.startswith("ES") and len(n) == 11 else n


def seguidos(cosas):
    """«a, b y c», con «e» delante de lo que suena a «i» (IVA, IRPF, hijos)."""
    *antes, ultima = cosas or [""]
    return f"{', '.join(antes)}{' e ' if re.match(r'h?i(?!e)', ultima, re.I) else ' y '}{ultima}" if antes else ultima
