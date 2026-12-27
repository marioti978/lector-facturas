"""Lo que enseña y guarda la pantalla «Contabilidad»: el año por partida doble, lo que falta para cerrarlo, y lo que escribe una persona: la apertura, los asientos de ajuste, el
reparto del resultado y los datos del depósito.

Cada apartado lleva su versión, que es la huella de lo que tiene guardado (`version`). Con un solo número para toda la hoja del año, guardar un asiento dejaba sin poder guardar los
datos del depósito que se acababan de escribir en la misma página, y había que recargarla y perderlos. Lo que no vale no se guarda, y se dice por qué (`NoVale`)."""

import hashlib
import json
import secrets

from . import partidas as P
from .bandeja import quieta
from .importes import eur as _euros
from .pgc import existe
from .trimestre import AÑOS

# lo que guarda cada apartado en la hoja del año
PARTES = {"apertura": ("apertura", "pyg_anterior"), "ajustes": ("ajustes",), "reparto": ("aplicacion",), "deposito": ("deposito", "memoria_final", "memoria_borrador")}
TRIMESTRES = ("03-31", "06-30", "09-30")  # los días a los que se puede sacar el balance, además del 31 de diciembre


class NoVale(Exception):
    """No se guarda. El mensaje es para la persona."""


class Cambiado(NoVale):
    """Ese apartado se ha guardado en otra ventana después de abrir esta. `version`: la de ahora, para guardar lo de aquí si la persona lo dice."""

    def __init__(self, version):
        super().__init__("Esto se ha cambiado en otra ventana después de abrir esta página.")
        self.version = version


def version(hoja, parte):
    return hashlib.sha256(json.dumps([hoja.get(k) for k in PARTES[parte]], sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def _guardar(b, año, parte, era, lo_suyo):
    """Guarda ese apartado si sigue como cuando se abrió. `lo_suyo(hoja)`: lo que se pone en ella."""
    from .cuentas import _turno

    if año not in AÑOS:
        raise NoVale(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    with _turno, b.turno():
        hoja = b.hoja(año)
        if (ahora := version(hoja, parte)) != era:
            raise Cambiado(ahora)
        b.guardar_hoja(año, hoja | lo_suyo(hoja) | {"version": hoja["version"] + 1})


@quieta
def ver(b, año, hasta=""):
    """La página de ese año. `hasta` («AAAA-MM-DD»): el balance, los resultados y las sumas, a ese día. `avisos_donde`: a dónde lleva cada aviso (`donde.de`)."""
    from . import donde, sociedades

    base = {"negocio": b.negocio["nombre"], "año": año, "años": list(AÑOS)}
    if año not in AÑOS:
        return base | {"error": f"El año va de {min(AÑOS)} a {max(AÑOS)}."}
    try:
        r = P.llevar(b, año)
    except P.NoSeLleva as e:
        return base | {"error": str(e)}
    hoja, dias = b.hoja(año), [f"{año}-{d}" for d in TRIMESTRES]
    asientos = P.a_dia(r["asientos"], hasta) if hasta in dias else r["asientos"]
    filas, resultado = P.pyg(asientos)
    avisos, impuesto, por_corregir = [x for x in r["avisos"] if x not in {c["texto"] for c in r["cotejo"]}], r["impuesto"], {}
    if impuesto:
        impuesto = impuesto | {"cambiados": [x | {"dicho": sociedades.dicho(x["clave"], año), "hacer": sociedades.que_hacer(x), "corrige": sociedades.se_corrige(x)} for x in impuesto["cambiados"]]}
        por_corregir = {sociedades.aviso_cambiado(x, año): {"enlace": sociedades.enlace(año), "texto": "Ver qué cambia"} for x in impuesto["cambiados"]} | {
            x: {"enlace": sociedades.enlace(año - 1), "texto": "Ver qué cambia"} for x in avisos if x.startswith(f"La apertura sale del cierre de {año - 1}, que ha cambiado")}
    return base | {"comprobaciones": r["comprobaciones"], "avisos": avisos, "avisos_donde": [por_corregir.get(x) or donde.de(x, año, 4) for x in avisos], "pendiente": r["pendiente"],
                   "dias": dias, "hasta": hasta if hasta in dias else "", "balance": P.balance(asientos), "pyg": {"filas": filas, "resultado": resultado},
                   "sumas": P.sumas_y_saldos(asientos), "impuesto": impuesto, "cuentas_anuales": _cuentas_anuales(b, año, hoja) if impuesto else None,
                   # el día en que se marcaron como presentados el 200 y cada 202 de ese año
                   "marcas": {c: m["dia"] if isinstance(m, dict) else m for c, m in (b.otros_presentados.get(año) or {}).items() if c == "200" or c.startswith("202 ")},
                   "apertura": {"filas": hoja.get("apertura") or [], "anterior": hoja.get("pyg_anterior") or [], "version": version(hoja, "apertura"), "origen": r["apertura"],
                                "cotejo": r["cotejo"]},
                   "ajustes": {"filas": hoja.get("ajustes") or [], "version": version(hoja, "ajustes")}}


def _cuentas_anuales(b, año, hoja):
    from .cuentas_anuales import ACTIVO, DESTINOS, PASIVO, PYG, RETENCION_DIVIDENDO, preparar

    ca = preparar(b, año)
    linea = lambda c, t, n: [c, t, n, ca["actual"].get(c, 0), (ca["anterior"] or {}).get(c)]  # noqa: E731
    return {"balance": [linea(*x) for x in ACTIVO + PASIVO], "pyg": [linea(*x) for x in PYG], "errores": ca["errores"], "hay_anterior": ca["anterior"] is not None,
            "reparto": ca["reparto"] | {"destinos": DESTINOS, "version": version(hoja, "reparto"), "retencion_escrita": (hoja.get("aplicacion") or {}).get("retencion", ""),
                                        "tipo_retencion": RETENCION_DIVIDENDO},
            "avisos": [x for x in ca["avisos"] if "efectivo" in x or "capital social" in x or "sin casilla" in x] + [ca["sin_anterior"]] * bool(ca["sin_anterior"])}


@quieta
def diario(b, año):
    """El libro diario, con todos sus asientos, y el mayor, que sale de él."""
    if año not in AÑOS:
        raise NoVale(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    try:
        asientos = P.llevar(b, año)["asientos"]
    except P.NoSeLleva as e:
        raise NoVale(str(e)) from None
    return {"año": año, "asientos": [{k: a[k] for k in ("n", "fecha", "concepto", "origen", "apuntes")} for a in asientos], "mayor": P.mayor(asientos)}


def cierre(b, año):
    """Lo que hay que tener hecho para cerrar el año (`cierre.lista`)."""
    from .cierre import lista

    if año not in AÑOS:
        raise NoVale(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    return {"año": año, "puntos": lista(b, año)}


# --- lo que se guarda ---


def _lineas(crudo, maximo):
    if not isinstance(crudo, list):
        raise ValueError(crudo)
    filas = [{k: str(f.get(k) or "")[:20].strip() for k in ("cuenta", "debe", "haber")} for f in crudo[:maximo] if isinstance(f, dict)]
    return [f for f in filas if any(f.values())]


def _del_plan(filas, ya=()):
    """Que las cuentas existan, salvo las que ya estaban guardadas (`ya`): lo de una inventada no va a ninguna casilla de las cuentas anuales."""
    if sin := [c for f in filas if (c := f["cuenta"]) and not existe(c) and c not in ya]:
        raise NoVale(f"{'La cuenta' if len(sin) == 1 else 'Las cuentas'} {', '.join(dict.fromkeys(sin))} no {'está' if len(sin) == 1 else 'están'} en el Plan General de Contabilidad de "
                     "pymes: míralo.")


def guardar_apertura(b, año, p):
    """La apertura escrita a mano, entera, y los gastos e ingresos del año anterior (`anterior`): si algo no se entiende o no cuadra, no se guarda. Se guardaba con «Apertura
    guardada» y lo que faltaba iba a la 555."""
    filas, gastos = _lineas(p.get("filas"), 400), _lineas(p.get("anterior") or [], 400)
    (leidas, errores), (de_gastos, mal) = P.leer_apertura(filas), P.leer_apertura(gastos, "67")
    if errores or mal:
        raise NoVale((errores + mal)[0])
    _del_plan(filas + gastos, {f.get("cuenta") for f in b.hoja(año).get("apertura") or []} if año in AÑOS else ())
    if abs(dif := round(sum(v for _, v in leidas), 2)) > .005:
        raise NoVale(f"La apertura no cuadra: {P.descuadre(dif)}.")
    resultado, en_129 = (round(-sum(v for c, v in x if c[0] in "67" or c[:3] == "129"), 2) for x in (de_gastos, leidas))
    if gastos and resultado != en_129:  # sin esto, el balance del año anterior no daría el resultado de su cuenta de resultados
        raise NoVale(f"Los gastos e ingresos de {año - 1} dan un resultado de {_euros(resultado)} y en la apertura la 129 lleva {_euros(en_129)}: tiene que ser el mismo.")
    _guardar(b, año, "apertura", p.get("version"), lambda _: {"apertura": filas, "pyg_anterior": gastos})


def guardar_ajustes(b, año, p):
    """Los asientos de ajuste del año, enteros: los que no se entienden o no cuadran no se guardan, y se dice."""
    if not isinstance(p.get("ajustes"), list):
        raise ValueError(p)
    filas, ya = [], {str(x.get("id")) for x in (b.hoja(año).get("ajustes") or [] if año in AÑOS else ())}
    for x in p["ajustes"][:200]:
        if not isinstance(x, dict) or not isinstance(x.get("apuntes"), list):
            raise ValueError(x)
        filas.append({"id": str(x.get("id") or secrets.token_hex(4))[:16], "fecha": str(x.get("fecha") or "")[:10], "concepto": str(x.get("concepto") or "").strip()[:120],
                      "apuntes": _lineas(x["apuntes"], 30), **({"no_deduce": "si"} if x.get("no_deduce") == "si" else {})})
    if errores := P.leer_ajustes(filas, año)[1]:
        raise NoVale(errores[0])
    _del_plan([a for x in filas if x["id"] not in ya for a in x["apuntes"]])  # lo que ya estaba guardado se queda
    _guardar(b, año, "ajustes", p.get("version"), lambda _: {"ajustes": filas})


def guardar_reparto(b, año, p):
    """Cómo se aplica el resultado, si no es como se propone. Sin `filas`, se vuelve a la propuesta."""
    from .cuentas_anuales import DESTINOS, _e, preparar
    from .importes import cantidad

    if p.get("filas") is None:
        return _guardar(b, año, "reparto", p.get("version"), lambda _: {"aplicacion": {}})
    if not isinstance(p["filas"], dict) or año not in AÑOS:
        raise ValueError(p)
    filas = {c: str(p["filas"].get(c) or "").strip()[:20] for c, _ in DESTINOS}
    leidas = {c: cantidad(v or "0") for c, v in filas.items()}
    for c, t in DESTINOS:
        if leidas[c] is None or leidas[c] < 0:
            raise NoVale(f"«{filas[c]}», en «{t}», no es un importe.")
    try:
        resultado, va = preparar(b, año)["reparto"]["resultado"], round(sum(leidas.values()), 2)
    except P.NoSeLleva as e:
        raise NoVale(str(e)) from None
    if resultado <= 0:
        raise NoVale("Este año no hay beneficio que repartir: la pérdida pasa a resultados negativos de ejercicios anteriores.")
    if va != resultado:
        raise NoVale(f"El reparto suma {_e(va)} € y el resultado es de {_e(resultado)} €: {'faltan' if va < resultado else 'sobran'} {_e(abs(round(resultado - va, 2)))} €.")
    retencion = str(p.get("retencion") or "").strip()[:20]
    if retencion and not 0 <= (-1 if (n := cantidad(retencion)) is None else n) <= leidas["526"]:
        raise NoVale("Lo que se retiene del dividendo tiene que ser un importe, y no más que el dividendo.")
    _guardar(b, año, "reparto", p.get("version"), lambda _: {"aplicacion": {"filas": {c: v for c, v in filas.items() if leidas[c]}, "retencion": retencion}})


def poner_dato(b, año, p):
    """Lleva a «Datos del año» algo de la apertura que allí falta o es otra cosa (`apertura.cotejar`): solo esos datos, y solo si lo pide una persona."""
    from .apertura import DATOS
    from .cuentas import _turno
    from .propuestas_libros import Invalida, _validar_dato

    if p.get("campo") not in DATOS:
        raise ValueError(p)
    try:
        datos = _validar_dato(b, {"año": año, "campo": p["campo"], "valor": str(p.get("valor") or "")})[1]
    except Invalida as e:
        raise NoVale(str(e)) from None
    with _turno, b.turno():
        hoja = b.hoja(año)
        b.guardar_hoja(año, hoja | {"datos": {**hoja["datos"], datos["campo"]: datos["valor"]}, "version": hoja["version"] + 1})


# --- el depósito ---


@quieta
def deposito(b, año):
    """Los datos del depósito, lo que falta y la memoria. `suyos`: los apartados de la memoria que ha escrito una persona; los demás siguen al borrador."""
    from .deposito import CAMPOS, JUNTA, REGISTROS, TIPOS_DOC, borrador_memoria, falta_memoria, leer_datos, memoria_de

    if año not in AÑOS:
        raise NoVale("año no válido")
    hoja, borrador = b.hoja(año), borrador_memoria(b, año)
    if not borrador:
        raise NoVale("Las cuentas anuales para el Registro Mercantil son de las sociedades que llevan aquí su contabilidad.")
    datos, falta = leer_datos(hoja.get("deposito"), año)
    memoria, suyos = memoria_de(hoja, borrador)
    return {"año": año, "version": version(hoja, "deposito"), "campos": CAMPOS, "junta": JUNTA, "registros": REGISTROS, "tipos_doc": TIPOS_DOC, "datos": datos,
            "falta": falta + falta_memoria(hoja, borrador), "memoria": memoria, "suyos": suyos, "borrador": borrador}


def guardar_deposito(b, año, p):
    from .deposito import borrador_memoria, con_su_borrador, leer_datos

    if not isinstance(p.get("datos"), dict) or not isinstance(p.get("memoria"), list):
        raise ValueError(p)
    memoria = [[str(t)[:120], str(x)[:20000]] for t, x in p["memoria"][:20]]
    datos, borrador = leer_datos(p["datos"], año)[0], borrador_memoria(b, año) if año in AÑOS else []
    _guardar(b, año, "deposito", p.get("version"), lambda hoja: {"deposito": datos} | con_su_borrador(hoja, memoria, borrador))
