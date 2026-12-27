"""Ventanilla única de la Unión (OSS, arts. 163 octiesdecies y siguientes de la Ley del IVA): las ventas a distancia de bienes y los
servicios a particulares de otros países de la UE, con el IVA del país del comprador, que se declaran y pagan aquí con el modelo 369.

- Al emitir (`emitir`, «Ventanilla única»), cada línea lleva un tipo de IVA del país de consumo (`datos/oss_tipos.json`). En el registro
  VERI*FACTU van con la clave de régimen 17 y como no sujetas por reglas de localización (N2), sin cuota (validaciones 15.4 y 17 de la
  AEAT): el importe del registro es la base; el IVA del otro país va en la factura y en el 369.
- En el 303 van en la casilla 123 (no sujetas por localización acogidas a la ventanilla única); en el 390, en la 126; en los libros,
  con la clave 17.
- El 369 del trimestre (régimen de la Unión, páginas 04 y 05 del diseño DR369e21: servicios y bienes desde España): por país de consumo
  y tipo, base y cuota; S si es el tipo general del país, R si es uno reducido. Se presenta hasta el último día del mes siguiente, también
  sin ventas («sin actividad»), mientras se esté dado de alta en la ventanilla.
- Lo que rectifica una venta de un trimestre ya declarado no se resta del de ahora: va en las correcciones (apartado 7, página 08), por
  país, ejercicio y trimestre, con la diferencia de IVA en más o en menos, hasta tres años después del plazo de aquel 369 (luego, ante
  ese país). El saldo de cada país es lo suyo con sus correcciones: el negativo lo devuelve ese país, en la cuenta del modelo 035, y no
  se resta de lo de otro. A ingresar, la suma de los positivos (ayuda de la AEAT del 369, apartados 7 y 8).
- Límite de 10.000 € (art. 73 de la Ley del IVA): con menos, las ventas a particulares de otros países llevan IVA español salvo que se
  opte por el del destino (dos años); si se pasa, desde ese momento, el del destino. Se avisa.

No se hace: los establecimientos en otros países (páginas 06 y 07), la ventanilla de importación (IOSS) ni la exterior."""

import json
import re
from calendar import monthrange
from datetime import date
from pathlib import Path

from .importes import eur as _eur

DATOS = Path(__file__).parent / "datos"
LIMITE = 10_000
A_MANO = "??"  # el país de una venta escrita a mano en «Ingresos»: no se sabe, y el 369 no se puede hacer
CLASES = {
    "bienes": "Ventas a distancia de bienes",
    "servicios": "Servicios a particulares",
}


def tabla():
    return json.loads((DATOS / "oss_tipos.json").read_text(encoding="utf-8"))["paises"]


def tipos(pais):
    """[(tipo, «S» o «R»)] de un país de la UE (sin España); KeyError si no es uno."""
    p = tabla()[pais]
    return [(p["general"], "S")] + [(t, "R") for t in p["reducidos"]]


def clase_tipo(pais, tipo):
    """«S» si es el tipo general del país, «R» si es uno reducido; None si no es suyo."""
    return next((c for t, c in tipos(pais) if abs(t - tipo) < 1e-9), None)


def corrige(x):
    """(año, trimestre) de la venta que rectifica esta línea, si es de un trimestre anterior al suyo; None si no."""
    r = x.get("rectifica") or ""
    if not re.match(r"\d{4}-\d\d", r):
        return None
    de = int(r[:4]), (int(r[5:7]) - 1) // 3 + 1
    return de if de < (int(x["fecha"][:4]), x["t"]) else None


def modelo_369(t, ingresos):
    """El del trimestre: «filas» {(clase, país, tipo): {base, cuota, lineas}} de sus ventas; «correcciones» {(país, año, trimestre): {cuota,
    lineas}} de las de trimestres anteriores; «saldos» {país: su cuota con sus correcciones} y «total», lo que se ingresa."""
    filas, correcciones, saldos = {}, {}, {}
    for x in ingresos:
        if x["t"] != t or not x.get("oss") or x["oss"] == A_MANO:
            continue
        if de := corrige(x):
            f = correcciones.setdefault((x["oss"], *de), {"cuota": 0.0, "lineas": []})
        else:
            f = filas.setdefault((x["oss_clase"], x["oss"], x["tipo_oss"]), {"base": 0.0, "cuota": 0.0, "lineas": []})
            f["base"] = round(f["base"] + x["base"], 2)
        f["cuota"] = round(f["cuota"] + x["iva_oss"], 2)
        f["lineas"].append(x)
        saldos[x["oss"]] = round(saldos.get(x["oss"], 0) + x["iva_oss"], 2)
    return {
        "filas": dict(sorted(filas.items())),
        "correcciones": dict(sorted(correcciones.items())),
        "saldos": dict(sorted(saldos.items())),
        "total": round(sum(n for n in saldos.values() if n > 0), 2),
    }


def sin_actividad(t, ingresos, antes):
    """Si el 369 de este trimestre toca sin ventas que declarar: las hubo antes por la ventanilla (este año o el anterior, `antes`)."""
    return not any(x["t"] == t and x.get("oss") for x in ingresos) and any(x.get("oss") for x in [*antes, *(x for x in ingresos if x["t"] < t)])


def plazo(año, t):
    """El último día del mes siguiente al trimestre: no se alarga aunque caiga en fin de semana o festivo (calendario del contribuyente)."""
    a, mes = (año + 1, 1) if t == 4 else (año, 3 * t + 1)
    return date(a, mes, monthrange(a, mes)[1])


def _cual(año, t):
    return f"{t}.{'er' if t in (1, 3) else 'º'} trimestre de {año}"


def a_particulares_ue(x):
    """Venta a un particular de otro país de la UE (sin su número de IVA, o dicho al emitirla): la que cuenta para el límite de 10.000 €."""
    from .verifactu import UE

    return (
        x.get("pais", "ES") in UE
        and x.get("pais") != "ES"
        and (x.get("particular") or not (x.get("nif") and re.match(r"[A-Z]{2}", x["nif"])))
    )


def avisos(t, ingresos, antes=()):
    """El límite de 10.000 € (este año y el anterior: `antes`, sus ingresos) y lo que no se prepara."""
    a = []
    hasta_ahora = [
        x for x in ingresos if x["t"] <= t and (x.get("oss") or a_particulares_ue(x))
    ]
    total = round(sum(x["base"] for x in hasta_ahora), 2)
    total_antes = round(
        sum(x["base"] for x in antes if x.get("oss") or a_particulares_ue(x)), 2
    )
    con_iva_es = [x for x in hasta_ahora if not x.get("oss") and x["cuota"]]
    if (total > LIMITE or total_antes > LIMITE) and con_iva_es:
        a.append(
            (
                "antes",
                f"Ventas a particulares de otros países de la UE: pasan de 10.000 € ({_eur(max(total, total_antes))}) y hay facturas con IVA "
                f"español ({', '.join(sorted({x['numero'] for x in con_iva_es})[:6])}). Desde que se pasa, llevan el IVA del país del comprador "
                "(art. 73 de la Ley del IVA): ventanilla única (369). Si son servicios que se prestan aquí (hostelería, por ejemplo), no cuentan.",
            )
        )
    if (
        any(x.get("oss") for x in hasta_ahora)
        and total <= LIMITE
        and total_antes <= LIMITE
    ):
        a.append(
            (
                "ojo",
                "Ventanilla única con menos de 10.000 € de ventas a particulares de la UE: es la opción por el IVA del país de destino "
                "(art. 73 de la Ley del IVA), que obliga dos años.",
            )
        )
    # una factura en negativo se resta de lo del trimestre si rectifica una venta suya, y va en las correcciones si es de otro. La línea lo
    # dice en «rectifica»; si no lo dice, no se sabe. Con «369: » delante no se hace el fichero
    if a_mano := [x for x in ingresos if x["t"] == t and x.get("oss") == A_MANO]:
        a.append(("antes", f"369: hay ventas por la ventanilla única escritas a mano ({_eur(sum(x['base'] for x in a_mano))}): no dicen de qué país son ni su IVA. "
                           f"Hay que presentarlo a mano en el formulario de Hacienda, con lo de cada país, hasta el {plazo(int(a_mano[0]['fecha'][:4]), t):%d/%m/%Y}."))
    suyas = [x for x in ingresos if x["t"] == t and x.get("oss") and x["oss"] != A_MANO]
    if restan := sorted({x["numero"] or "sin número" for x in suyas if x["base"] < 0 and not x.get("rectifica")}):
        a.append(("antes", f"369: hay facturas de la ventanilla única que restan y no dicen qué venta rectifican ({', '.join(restan[:6])}): si es de un "
                           "trimestre ya declarado, va como corrección de aquel periodo. Hay que presentarlo a mano en el formulario de Hacienda."))
    m = modelo_369(t, ingresos)
    if m["correcciones"]:
        a.append(("ojo", "Modelo 369: lleva correcciones de ventas de trimestres ya declarados, con la diferencia de IVA de cada uno: "
                         + "; ".join(f"{tabla()[p]['nombre']}, {_cual(año, q)}, {_eur(f['cuota'])}" for (p, año, q), f in m["correcciones"].items()) + "."))
        viejas = [(p, año, q) for (p, año, q), f in m["correcciones"].items() if (int(f["lineas"][0]["fecha"][:4]) - año) * 4 + t - q > 12]
        if viejas:
            a.append(("antes", "369: han pasado más de tres años del plazo de lo que se corrige ("
                               + "; ".join(f"{tabla()[p]['nombre']}, {_cual(año, q)}" for p, año, q in viejas)
                               + "): ya no se corrige por la ventanilla única, sino directamente ante la hacienda de ese país."))
    if negativos := [(p, -n) for p, n in m["saldos"].items() if n < 0]:
        a.append(("ojo", "Modelo 369: con las correcciones queda IVA a tu favor en " + "; ".join(f"{tabla()[p]['nombre']}, {_eur(n)}" for p, n in negativos)
                         + ". Lo devuelve ese país, en la cuenta que diste en el modelo 035: no se resta de lo de otros países."))
    return a


def titulos(m):
    return [
        (
            f"{c}|{p}|{t:g}",
            f"{CLASES[c]} a {tabla()[p]['nombre']}, IVA del {t:g} %".replace(".", ","),
        )
        for c, p, t in m["filas"]
    ] + [(f"corrige|{p}|{año}|{t}", f"Corrección de lo declarado de {tabla()[p]['nombre']} en el {_cual(año, t)}") for p, año, t in m["correcciones"]]


# ---------------------------------------------------------------- el fichero (diseño DR369e21, régimen de la Unión)


def _num(n, largo=17):
    """Numérico del 369: cifras sin separador, 2 decimales, a la derecha con ceros y el signo «-» delante (nota 4 del diseño)."""
    v = round(abs(n) * 100)
    return ("-" if n < 0 else "") + str(v).rjust(largo - (1 if n < 0 else 0), "0")


def _pagina(p, valores):
    """El texto de una página: {n: texto ya con su largo} y lo demás, constante o en blanco (los numéricos vacíos, también en blanco)."""
    sale = []
    for c in p["campos"]:
        lon = int(c["lon"])
        if c["n"] in valores:
            v = valores[c["n"]]
        elif m := re.search(r'Constante "([^"]*)"', c["contenido"]):
            v = m[1]
        else:
            v = ""
        if len(v) > lon:
            raise ValueError(f"campo {c['n']} de {p['hoja']}: no cabe «{v}»")
        sale.append(v.ljust(lon))
    return "".join(sale)


def fichero_369(año, t, declarante, m):
    """Bytes del 369 trimestral del régimen de la Unión (páginas 00 y 04 a 09) para importarlo en la sede. `declarante`: {nif, nombre}.
    Igual, campo a campo, que el fichero de ejemplo de la AEAT («DR_UN_12345678A_2021_3…»), menos el tipo de pago, que se elige allí."""
    from .anual import nombre_oficial
    from .ficheros_aeat import diseño

    d = {p["hoja"][:6]: p for p in diseño("369", año)["paginas"]}
    quien = {
        5: "MOSS",
        6: "D",
        11: "ES",
        12: declarante["nif"].ljust(15),
        13: nombre_oficial(declarante["nombre"], declarante["nif"], 125),
        14: str(año),
        15: "T",
        16: f"{t:2d}",  # las fechas (17 y 18) solo van si no es el trimestre entero: al cambiar a mitad de país de identificación
        19: "0" if m["filas"] or m["correcciones"] else "1",
    }

    def ventas(clase):
        return [(pais, _num(tipo, 5), clase_tipo(pais, tipo) or "S", _num(f["base"]), _num(f["cuota"]))
                for (c, pais, tipo), f in m["filas"].items() if c == clase]

    def paginas(hoja, comunes, complementaria, desde, filas):
        """La página con sus filas, de 28 en 28: las que no caben van en la misma página repetida, con la «C» de complementaria."""
        sale = []
        for i in range(0, max(1, len(filas)), 28):
            v = dict(comunes) | ({complementaria: "C"} if i else {})
            for j, fila in enumerate(filas[i:i + 28]):
                v |= {desde + 5 * j + k: x for k, x in enumerate(fila)}
            sale.append(_pagina(d[hoja], v))
        return "".join(sale)

    cuerpo = (
        _pagina(d["T36900"], {})
        + paginas("T36904", quien, 10, 20, ventas("servicios"))
        + paginas("T36905", {}, 5, 6, ventas("bienes"))
        + _pagina(d["T36906"], {})
        + _pagina(d["T36907"], {})
        + paginas("T36908", {}, 5, 6, [(pais, str(de), "T", f"{q:2d}", _num(f["cuota"])) for (pais, de, q), f in m["correcciones"].items()])
        + _pagina(d["T36909"], {})
    )
    cabecera = f"<T3690{año}{t}T0000>" + " " * 92 + declarante["nif"].rjust(9, "0")[:9] + " " * 210
    return (cabecera + cuerpo + f"</T3690{año}{t}T0000>").encode("latin-1")
