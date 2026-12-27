"""El IVA en una sola declaración al año: el régimen especial de los pequeños empresarios y profesionales, desde 2027 (arts. 163 novovicies a 163
duotricies de la Ley del IVA y, en su Reglamento, 33.1, 61 octodecies, 71 y disposición transitoria séptima; Real Decreto-ley 43/2026).

- Lo pueden elegir las personas físicas, y las comunidades de bienes o sociedades civiles formadas solo por ellas, que el año anterior no pasaron
  de 85.000 € de volumen de operaciones (elevado al año, si empezaron en él). No cabe con el simplificado, el criterio de caja ni el 303 de cada
  mes; quien lo presenta solo por estar en la devolución mensual sale de ella al elegirlo. Se pide en el 036, en diciembre; para 2027, en marzo.
- De enero a septiembre no se presenta nada. El 20 de abril, de julio y de octubre Hacienda cobra, en la cuenta que se puso en el 036, la cuarta
  parte de lo que salió de IVA el año anterior (la cuota de referencia), que enseña en la sede los cinco primeros días de esos meses. Si no salió
  a ingresar, o se acaba de empezar, nada. Aquí es un «303» con dos casillas: «pago» y la 71.
- En enero, una declaración con todo el año, que resta lo cobrado esos tres días («pagos»).

El 23-dic-2026 no está aprobado el modelo de esa declaración: aquí sale la cuenta, con las casillas del 303, y no su fichero. Tampoco se sabe si
habrá que presentar además el 390, que por ahora toca: solo lo quita una Orden (art. 71.7 del Reglamento)."""

from datetime import date

from .comprobar import fecha_escrita
from .importes import eur

LIMITE = 85000
PAGO = "Pago a cuenta del IVA"
DEL_AÑO = "IVA de todo el año"  # el 303 de enero


def dia_de_cobro(año, t):
    """El día en que Hacienda cobra el pago a cuenta de uno de los tres primeros trimestres."""
    from .resumen import habil

    return habil(date(año, 3 * t + 1, 20))


def volumen(ingresos):
    """El volumen de operaciones de esos ingresos (art. 121 de la Ley del IVA): las ventas con IVA o sin él, sin las no sujetas, las subvenciones y las
    indemnizaciones, ni lo que se saca por los bienes de inversión y los inmuebles del negocio. Es la casilla 108 del 390."""
    return round(sum(x["base"] for x in ingresos if x.get("causa") != "N1" and not x.get("que_es") and not x.get("no_habitual")), 2)


def primera_venta(b, año, ingresos):
    """El día de la primera venta de `año` si es de febrero en adelante y en la carpeta no hay nada de antes: puede que el negocio empezara entonces. Si
    no, ""."""
    from .trimestre import AÑOS

    dia = min((x["fecha"] for x in ingresos), default="")
    if dia < f"{año}-02" or any((f["datos"].get("fecha") or "9") < str(año) for f in b.todas()) or año - 1 in AÑOS and any(b.hoja(año - 1)["ingresos"].values()):
        return ""
    return dia


def referencia(año, hechos, meses, primero=1):
    """La cuota de referencia de `año`, con lo que se presentó el anterior: la suma de lo que dio cada 303 (la 46 y, en el simplificado, la 58), sin
    contar lo que se compensara de antes. Vale lo declarado hasta el 31 de marzo: lo que se corrigiera después, no. None si falta alguno. `hechos`:
    {trimestre: lo guardado al presentarlo}, desde el `primero` en que hubo negocio; `meses`: lo mismo de cada mes, con el SII."""
    suyos, hechos = [], {q: c for q, c in hechos.items() if q >= primero}
    for c in (meses if "12" in meses else hechos if set(hechos) == set(range(primero, 5)) else {}).values():
        despues = next((x for x in c.get("corregido") or () if x["que"].startswith("303") and x["dia"] > f"{año}-03-31"), None)
        suyos.append(despues["antes"] if despues else c.get("303"))
    if not suyos or not all(suyos):
        return None
    return round(sum(c.get("46", 0) + c.get("58", 0) for c in suyos), 2)


def tarjeta(año, t, pago, enero):
    """Lo que dice la pantalla de uno de los tres pagos a cuenta: {titulo, cobra (cuándo), nota (cómo va la declaración de enero)}. `enero`: el 303 del 4.º
    trimestre, con lo apuntado del año hasta ahora."""
    sale, pagos = enero["71"], enero.get("pagos", 0)
    como = f"saldrían {eur(sale)} a pagar" if sale > 0 else f"quedarían {eur(-sale)} a tu favor" if sale < 0 else "saldría a cero"
    return {"titulo": PAGO, "cobra": f"que cobra Hacienda en tu cuenta el {fecha_escrita(dia_de_cobro(año, t).isoformat())}, sin que presentes nada" if pago else
            "este trimestre no se paga ni se presenta nada de IVA",
            "nota": f"Con lo apuntado del año hasta ahora, en la declaración de enero {como}" + (f", ya restados los {eur(pagos)} de los pagos a cuenta." if pagos else ".")}


def frase(m, final):
    """Un pago a cuenta contado sin jerga."""
    return ("Tu IVA se declara una vez al año, en enero. " + (
        f"Mientras, Hacienda te cobra tres adelantos: cada uno, la cuarta parte de lo que salió el año pasado ({eur(final)}). En enero se hace la cuenta de todo el año y se restan."
        if final else "Hasta entonces no hay nada que presentar ni que pagar."))


def avisos(año, t, datos, hecho, antes, este, serian=None, empezo="", consta=False):
    """[(gravedad, texto)]. `hecho`: lo presentado del año; `antes` y `este`: el volumen de operaciones del año anterior y el de este, con lo apuntado aquí;
    `serian`: la cuota de referencia que saldría de lo apuntado del año anterior, si no consta como presentado; `empezo`: qué día empezó
    el negocio, si fue el año anterior (`consta`), o lo de `primera_venta` de ese año."""
    from .atribucion import es_persona, llamarlo

    a, cambia = [], " Cambia el «Régimen de IVA» en «Datos del año»."
    # quién no puede
    if datos["sociedad"]:
        a.append(("antes", "IVA en declaración anual: una sociedad no la puede elegir (art. 163 novovicies de la Ley del IVA). Es de personas físicas, y de comunidades de "
                           "bienes o sociedades civiles formadas solo por ellas." + cambia))
    if empresas := [llamarlo(x) for x in datos["participes"] if x["nif"] and not es_persona(x["nif"])]:
        a.append(("antes", f"IVA en declaración anual: no la puede elegir un negocio de varios si alguno no es una persona ({', '.join(empresas)}; art. 163 novovicies de la "
                           "Ley del IVA)." + cambia))
    if datos["criterio_caja"]:
        a.append(("antes", "IVA en declaración anual: no se puede tener a la vez que el criterio de caja (art. 163 tricies de la Ley del IVA). Deja solo uno en «Datos del año»."
                  + (" Quien estaba en el de caja al acabar 2026 puede pasarse en marzo de 2027, y entonces tiene que rectificar las facturas que ha hecho desde el 1 de enero "
                     "para quitarles la mención «régimen especial del criterio de caja»." if año == 2027 else "")))
    if datos.get("sii") and datos["sii_motivo"] != "voluntario":
        a.append(("antes", "IVA en declaración anual: no la puede elegir quien presenta un 303 cada mes (art. 163 tricies de la Ley del IVA). Si es solo por estar en el "
                           "registro de devolución mensual, al elegirla se sale de él, y del SII: quítalo en «Datos del año». Si no, cambia allí el «Régimen de IVA»."))
    if antes > LIMITE:
        a.append(("antes", f"IVA en declaración anual: solo la puede elegir quien no pasó de {eur(LIMITE)} de volumen de operaciones el año anterior, y en {año - 1} fueron "
                           f"{eur(antes)} (art. 163 tricies de la Ley del IVA)." + cambia))
    elif empezo:  # quien empezó ese año eleva al año lo que vendió
        dias = (date(año, 1, 1) - date.fromisoformat(empezo)).days
        if (al_año := round(antes * (date(año, 1, 1) - date(año - 1, 1, 1)).days / dias, 2)) > LIMITE:
            a.append(("antes", f"IVA en declaración anual: el negocio empezó el {fecha_escrita(empezo)}, y lo vendido en {año - 1} se eleva al año entero para ver si se puede elegir (art. 163 "
                               f"novovicies de la Ley del IVA): son {eur(al_año)}, más de {eur(LIMITE)}." + cambia) if consta else
                     ("revisa", f"IVA en declaración anual: la primera venta apuntada de {año - 1} es del {fecha_escrita(empezo)}. Si el negocio empezó entonces, lo vendido se eleva al año "
                                f"entero para ver si se puede elegir (art. 163 novovicies de la Ley del IVA): serían {eur(al_año)}, más de {eur(LIMITE)}. Compruébalo."))
    if sueltos := [q for q, c in sorted(hecho.items()) if q < 4 and (c.get("303") or {}).get("46") and "pago" not in c["303"]]:
        a.append(("antes", f"IVA en declaración anual: el {' y el '.join(f'{q}T' for q in sueltos)} de {año} {'consta' if len(sueltos) == 1 else 'constan'} como presentado"
                           f"{'' if len(sueltos) == 1 else 's'} con su 303, y el régimen vale para el año entero. Si se presentó así, el tuyo es el general: cámbialo en "
                           "«Datos del año». Si no, quita la marca de presentado y vuelve a ponerla."))
    # lo que falta y lo que hay que saber
    if datos["cuota_referencia"] is None:
        a.append(("antes" if t == 4 else "revisa", f"IVA en declaración anual: falta la cuota de referencia, lo que salió de IVA en {año - 1} sumando sus declaraciones. De ella salen "
                  "los pagos a cuenta que cobra Hacienda, y mientras aquí son cero. Se ve en la sede los cinco primeros días de abril, julio y octubre (el importe de cada "
                  "pago, por cuatro): escríbela en «Datos del año»; si empezaste este año, un 0."
                  + (f" Con lo apuntado aquí de {año - 1} serían {eur(serian)}." if serian else "")))
    a.append(("ojo", "IVA en declaración anual: de enero a septiembre no se presenta nada de IVA. El 20 de abril, de julio y de octubre Hacienda cobra en tu cuenta la cuarta parte de lo que "
                     "salió de IVA el año anterior, y en enero se declara el año entero, restando esos tres pagos. Se elige en el modelo 036, con la cuenta en la que se cobra: para "
                     "2027, en marzo; después, en diciembre del año anterior o al darse de alta. El modelo de la declaración de enero aún no está aprobado: aquí sale la cuenta, pero no "
                     "su fichero."))
    if este > LIMITE:
        a.append(("ojo", f"IVA en declaración anual: este año el volumen de operaciones ({eur(este)}) pasa de {eur(LIMITE)}: el que viene vuelves al 303 de cada trimestre (art. "
                         "163 tricies de la Ley del IVA)."))
    return a
