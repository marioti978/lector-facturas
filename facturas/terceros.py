"""Datos de proveedores y clientes que no vienen en los importes: la provincia, que pide el 347.

Se propone sola desde el código postal: el de la factura electrónica o, en un PDF, el que aparece junto a un nombre de población y no es
el del propio negocio (ese sale en todas sus facturas). Lo que escribe la persona manda."""

import re
from collections import Counter

PROVINCIAS = {
    "01": "Álava",
    "02": "Albacete",
    "03": "Alicante",
    "04": "Almería",
    "05": "Ávila",
    "06": "Badajoz",
    "07": "Baleares",
    "08": "Barcelona",
    "09": "Burgos",
    "10": "Cáceres",
    "11": "Cádiz",
    "12": "Castellón",
    "13": "Ciudad Real",
    "14": "Córdoba",
    "15": "A Coruña",
    "16": "Cuenca",
    "17": "Girona",
    "18": "Granada",
    "19": "Guadalajara",
    "20": "Gipuzkoa",
    "21": "Huelva",
    "22": "Huesca",
    "23": "Jaén",
    "24": "León",
    "25": "Lleida",
    "26": "La Rioja",
    "27": "Lugo",
    "28": "Madrid",
    "29": "Málaga",
    "30": "Murcia",
    "31": "Navarra",
    "32": "Ourense",
    "33": "Asturias",
    "34": "Palencia",
    "35": "Las Palmas",
    "36": "Pontevedra",
    "37": "Salamanca",
    "38": "Santa Cruz de Tenerife",
    "39": "Cantabria",
    "40": "Segovia",
    "41": "Sevilla",
    "42": "Soria",
    "43": "Tarragona",
    "44": "Teruel",
    "45": "Toledo",
    "46": "Valencia",
    "47": "Valladolid",
    "48": "Bizkaia",
    "49": "Zamora",
    "50": "Zaragoza",
    "51": "Ceuta",
    "52": "Melilla",
}
# código postal seguido de la población, como se escribe una dirección: «17190 Salt»
CP = re.compile(
    r"(?<![\d.,/-])((?:0[1-9]|[1-4]\d|5[0-2])\d{3})(?![\d.,/-])[ \t]{0,2}[-,]?[ \t]{0,2}(?=[A-ZÁÉÍÓÚÑÀÈÒÏÜÇ][A-Za-zÁÉÍÓÚÑÀÈÒÏÜÇáéíóúñàèòïüç'·]{2,})"
)


def codigos(texto):
    return set(CP.findall(texto or ""))


def junto_al_nif(nif, texto, cerca=400):
    """El código postal más cercano al NIF del proveedor: su dirección va con su NIF en el membrete, aunque sea del mismo pueblo que el negocio."""
    if len(nif) < 8 or not texto:
        return ""
    patron = re.compile(r"[\s.\-]?".join(map(re.escape, nif)), re.I)
    sitios = [m.start() for m in patron.finditer(texto)]
    mejor = min(((abs(m.start() - s), m.group(1)) for m in CP.finditer(texto) for s in sitios), default=(cerca + 1, ""))
    return mejor[1] if mejor[0] <= cerca else ""


def propuestas(facturas):
    """{nif: provincia} con `facturas` = [(nif, texto, cp de la electrónica)].

    Manda la electrónica; después, el código postal junto al NIF del proveedor; y si no hay, cualquiera que no sea el del negocio (el que
    sale en casi todas)."""
    todas = [codigos(t) for _, t, _ in facturas if t]
    propio = {cp for cp, n in Counter(cp for c in todas for cp in c).items() if n >= max(3, 0.5 * len(todas))}
    por_nif = {}
    for nif, texto, cp in facturas:
        votos = por_nif.setdefault(nif, Counter())
        if cp and cp[:2] in PROVINCIAS:
            votos[cp[:2]] += 5
        elif (junto := junto_al_nif(nif, texto)):
            votos[junto[:2]] += 3
        for c in codigos(texto) - propio:
            votos[c[:2]] += 1
    return {nif: c.most_common(1)[0][0] for nif, c in por_nif.items() if c}
