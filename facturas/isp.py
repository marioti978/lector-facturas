"""Inversión del sujeto pasivo en las compras: la factura llega sin IVA y el IVA lo declara quien la recibe, en los dos lados del 303 (art.
84.Uno.2.º de la Ley del IVA). Pasa con lo que presta alguien que no está establecido aquí (un programa de EE. UU., la publicidad en una red
social de fuera de la UE), con las obras entre promotor y contratista o entre contratistas, con la chatarra, con los inmuebles en los que se
renuncia a la exención, con móviles y portátiles por más de 10.000 €…

En cada proveedor («Tipo de gasto», `isp`) se dice si el IVA lo declara el negocio y a qué tipo. Sin decir nada se hace lo normal (`tipo`): las
compras a otro país de la UE y las facturas sin cuota que llevan la mención que obliga a poner el Reglamento de facturación (art. 6.1.m) van al
21 %, y lo de un proveedor de fuera de la UE del que se ha dicho el país, también, si no es mercancía ni un bien de inversión (que pasan por la
aduana y pagan allí su IVA: `aduana`). Lo de quien no se sabe de dónde es no se toca: hay un aviso.

Las líneas que salen de aquí (`apuntes.de_facturas`) llevan «clave»: «09» las de la UE e «ISP» las demás: casillas 12 y 13 del 303 (la 53 en el
simplificado), 27 y 28 del 390, «S» en la inversión del sujeto pasivo de los libros y del SII y línea aparte en el 347. No van por el
criterio de caja (art. 163 duodecies.Dos de la ley). Quien no presenta el 303 lo paga con el modelo 309 (`no_periodica`)."""

import re

from .importes import nif_extranjero, nif_valido
from .verifactu import PAISES as TODOS
from .verifactu import UE

OPCIONES = {"": "Lo normal", "21": "Sí, al 21 %", "10": "Sí, al 10 %", "4": "Sí, al 4 %", "no": "No"}
PAISES = ["US", "GB", "CH", "CN", *sorted(TODOS - UE - {"ES", "US", "GB", "CH", "CN"})]  # los de fuera de la Unión, delante los más corrientes
# la mención, también en catalán y en gallego (y como queda dentro de un JSON: «inversi\\u00f3n»)
MENCION = re.compile(r"inversi.{1,7}\s+d(?:el|o)\s+su(?:jeto|bjecte|xeito)\s+pas(?:ivo|siu)|\breverse[\s-]+charge", re.I)
# por qué tiene que verla una persona
MOTIVO = "sin IVA, y pone que lo declaras tú (inversión del sujeto pasivo): mira que sea para el negocio; el tipo se elige en «Trimestre», en «Tipo de gasto»"
# lo que no lleva IVA lo cobre quien lo cobre: seguros, intereses, comisiones del banco, tasas, sueldos… (art. 20 de la ley)
SIN_IVA_SIEMPRE = {"G04", "G05", "G07", "G08", "G10", "G20", "G23", "G24", "G26", "G34", "G44", "G45", "G46", "G47", "G48"}


def menciona(*textos):
    """Si la factura dice que el IVA lo declara quien la recibe: su texto o, de una electrónica, lo que se guardó al leerla."""
    return any(MENCION.search(t) for t in textos if t)


def de_fuera_de_la_ue(nif):
    """Ni un NIF español ni un número de IVA de otro país de la UE: puede ser de fuera de la Unión (o que la factura no lo traiga)."""
    return not nif_valido(nif) and not nif_extranjero(nif)


def tipo(f, trato, comunitaria, mercancia):
    """El tipo de IVA que declara quien compra en lo que la factura `f` trae sin cuota, o 0 si no le toca. `trato`: el de ese proveedor;
    `comunitaria`: es de otro país de la UE; `mercancia`: género o un bien de inversión."""
    dicho = trato.get("isp", "")
    if dicho:
        return 0 if dicho == "no" else int(dicho)
    return 21 if comunitaria or f.get("isp") or trato.get("pais") and not mercancia else 0


def avisos(t, gastos, sin_303=False, simplificado=False):
    """[(gravedad, texto)] de las compras del trimestre `t` en las que el IVA lo declara (o puede que lo declare) el negocio. `simplificado`: en
    módulos va en la 53, y se resta en la cuenta del año salvo que sea de un bien de inversión (`modulos.calcular`)."""
    mias, a = [x for x in gastos if x["t"] == t and not x.get("sin_factura") and not x.get("de_antes")], []
    mios = [x for x in mias if x.get("clave") == "ISP"]
    if (dichas := _lista({x["nombre"] for x in mios if x["isp"] != "texto"})) and not sin_303:
        a.append(("ojo", f"Compras en las que el IVA lo declaras tú (inversión del sujeto pasivo): {dichas}. " + (
            "Va en la casilla 53 del 303 de este trimestre y, si se deduce, se resta en la cuenta del año, que se hace en el último." if simplificado else
            "Va en los dos lados del 303: en las casillas 12 y 13 y, si se deduce, con las demás compras.")))
    if por_texto := _lista({f"{x['nombre']} {x['numero']}".strip() for x in mios if x["isp"] == "texto"}):
        a.append(("revisa", f"Facturas que dicen que el IVA lo declara quien las recibe (inversión del sujeto pasivo): {por_texto}. Se ha puesto al 21 %. Si es "
                            "otro tipo (el 10 % en la obra de una vivienda), elígelo en «Tipo de gasto de cada proveedor», en «El IVA lo declaras tú»."))
    dudas = _lista({f"{x['nombre']} {x['numero']}".strip() for x in mias if not x["clave"] and not x["cuota"] and not x.get("pais") and not x["isp"] and not x.get("ajeno") and not x.get("tique")
                    and x["base"] and x["concepto"] not in SIN_IVA_SIEMPRE and de_fuera_de_la_ue(x["nif"]) and not x.get("dua")})
    if dudas:
        a.append(("antes", f"Compras sin IVA a quien no tiene un NIF español ni un número de IVA de la UE: {dudas}. Si es de fuera de la UE (un programa, publicidad, un "
                           "servicio por Internet), el IVA lo declaras tú: elígelo en «Tipo de gasto de cada proveedor», en «El IVA lo declaras tú», y pon su país. Si es "
                           "mercancía, pon solo su país: su IVA se paga en la aduana. Si está exenta o es un recibo de aquí, elige «No»."))
    return a


def _lista(nombres, maximo=8):
    n = sorted(filter(None, nombres))
    return ", ".join(n[:maximo]) + (f" y {len(n) - maximo} más" if len(n) > maximo else "")
