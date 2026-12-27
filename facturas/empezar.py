"""Un año que empieza: lo que sigue como en el anterior mientras nadie escriba otra cosa.

Los datos de cada año se guardan aparte (`Bandeja.hoja`). Un año del que aún no hay nada escrito no parte de cero: el negocio sigue
siendo el mismo, con su epígrafe, su régimen de IVA, su método del IRPF y el tipo de gasto de cada proveedor. Antes, el 1 de enero todo
volvía a «Régimen general» y «Estimación directa simplificada»: había que elegir otra vez el tipo de gasto de cada proveedor y, mientras
no se escribiera, una factura emitida en enero salía con la clave de régimen que no era (la 01 en vez de la 18 del recargo de
equivalencia o la 07 del criterio de caja), en un registro VERI*FACTU que ya no se puede cambiar.

Lo que es de cada año no pasa: los importes, lo que quedó a compensar (sale del último 303 presentado, `cuentas._del_año_anterior`), las
unidades de los módulos (la pantalla ofrece las del año anterior) y lo que se opta año a año (pedir la devolución del IVA, la reserva de
capitalización…)."""
import re

from .importes import cantidad

# de «Datos del año»: lo que el negocio es y las opciones que siguen hasta que se renuncia a ellas
DATOS = ("forma", "inicio", "epigrafe", "actividad", "regimen_iva", "metodo_irpf", "prorrata", "prorratas_anteriores", "criterio_caja", "sii_motivo",
         "sii_entregas", "capital", "constitucion", "patrimonial", "modalidad_202", "vivienda", "pagos_130", "cese")
# el 130 que no hay que presentar: sigue sin tocar mientras no se diga otra cosa (y si por lo del año anterior sí tocara, se avisa:
# `pagos_130.avisos`); quien empezó ese año, y quien en su última renta tenía derecho a no presentarlo, lo tiene que volver a mirar
SIN_130 = ("retencion", "aeat")
MODULOS = ("epigrafe", "poblacion", "un_local", "vehiculo", "vehiculos", "temporada", "inicio", "transporte", "madrid_barcelona",
           "sin_datos_base", "horas_titular", "horas_conyuge", "horas_hijos", "titular_discapacidad", "mesas_capacidad")
# la persona y su familia, para la renta; sus importes (sueldo, planes, donativos, guardería…) son de cada año
RENTA = ("comunidad", "nacimiento", "discapacidad", "asistencia", "hijos", "hijos_compartidos", "hijos_discapacidad", "ascendientes_65",
         "ascendientes_75", "ascendientes_discapacidad", "dependiente", "madre", "familia_numerosa", "fn_de_mas", "conyuge_discapacidad_cargo",
         "conjunta", "conyuge_nacimiento", "conyuge_discapacidad", "monoparental", "autonomicas_quitar")
# la sociedad, quien presenta sus cuentas y quien certifica; la plantilla, el período medio de pago y las páginas son de cada ejercicio, y lo que pasó en la junta
# (cómo se reunió, qué día, si fue por unanimidad) lo dice cada año quien lo firma
DEPOSITO = ("forma", "irus", "domicilio", "municipio", "cp", "email", "actividad", "cnae", "registro", "tomo", "folio", "hoja", "consejo",
            "consejo_m", "presentante", "presentante_nif", "presentante_domicilio", "presentante_cp", "presentante_ciudad",
            "presentante_telefono", "presentante_email", "titulares", "administradores", "junta_lugar", "certifica", "cargo", "presidente")


def vacia():
    return {"version": 0, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {}}


def desde(antes, de):
    """La hoja de un año sin nada escrito, con lo que sigue de `antes`, la del año anterior. Lleva en «heredada» el año del que sale
    (`de`), para decirlo; al guardarla pasa a ser la de su año, con todo dentro."""
    datos, hoja = antes.get("datos") or {}, vacia()
    suyos = {c: datos[c] for c in DATOS if datos.get(c) and (c != "pagos_130" or datos[c] in SIN_130)}
    if datos.get("sii"):  # el mes desde el que se lleva: quien lo llevaba en diciembre lo lleva desde enero
        suyos["sii"] = "1"
    if datos.get("prorrata") and datos.get("prorrata_cambio"):  # lo que se dijo a Hacienda en el 303 del 4.º trimestre
        suyos["prorrata"] = "especial" if datos["prorrata_cambio"] == "optar" else "general"
    if datos.get("plantilla"):
        suyos["plantilla_antes"] = datos["plantilla"]
    if not datos.get("cese") and (cerro := (antes.get("modulos") or {}).get("baja")):  # el año que viene ya no hay módulos donde decirlo
        suyos["cese"] = cerro
    hoja["datos"] = suyos
    # el tipo de gasto de cada proveedor; lo dicho de una sola factura («NIF|número») era de aquella
    hoja["tratos"] = {k: dict(v) for k, v in (antes.get("tratos") or {}).items() if "|" not in k}
    # quienes forman una comunidad de bienes y su parte; el que salió ese año ya no está, y lo que ganó cada uno es de cada año
    siguen = [{c: v for c, v in x.items() if c not in ("desde", "hasta", "beneficio_anterior")} for x in antes.get("participes") or [] if not x.get("hasta")]
    aparte = {"modulos": _modulos(antes.get("modulos") or {}), "renta": _renta(antes.get("renta") or {}), "participes": siguen,
              "deposito": {c: v for c in DEPOSITO if (v := (antes.get("deposito") or {}).get(c))}}
    hoja |= {k: v for k, v in aparte.items() if v}
    return hoja | {"heredada": de} if hoja != vacia() else hoja


def _modulos(antes):
    """Los datos de módulos sin las unidades. Lo que en `antes` era de aquel año es, en el siguiente, lo del año anterior."""
    if not antes.get("epigrafe") or antes.get("baja"):  # si se cesó, el año que viene no hay actividad que seguir
        return {}
    suyos = {c: antes[c] for c in MODULOS if antes.get(c)}
    if not suyos.get("inicio") and re.match(r"\d{4}-", antes.get("alta") or ""):
        suyos["inicio"] = antes["alta"][:4]
    if antes.get("personas"):
        suyos["personas_antes"] = antes["personas"]
    abrio = [cantidad(antes.get(f"dias{q}")) or 0 for q in (1, 2, 3, 4)]
    if any(abrio):
        suyos["dias_antes"] = f"{sum(abrio):g}"
    unidades = {**(antes.get("enero") or {}), **(antes.get("media") or {})}
    asalariado = [cantidad(v) for k, v in unidades.items() if "asalariado" in k and "no asalariado" not in k]
    if unidades and None not in asalariado and not antes.get("alta"):  # de un año a medias, la media que la escriba quien la sabe
        suyos["asalariados_antes"] = f"{round(sum(asalariado), 2):g}".replace(".", ",")
    return suyos


def _renta(antes):
    suyos = {c: antes[c] for c in RENTA if antes.get(c)}
    if antes.get("inicio") == "primero":  # primer año con rendimiento positivo: el siguiente también tiene la reducción (art. 32.3)
        suyos["inicio"] = "segundo"
    return suyos


def unidades_de_antes(antes):
    """Las unidades de los módulos con las que se ofrece empezar el año: las de 1 de enero del anterior; de temporada, las medias (en
    ese caso la primera columna es lo que se trabajó de media el año anterior)."""
    m = antes.get("modulos") or {}
    if m.get("baja"):
        return {}
    enero, media = m.get("enero") or {}, m.get("media") or {}
    return {**enero, **media} if cantidad(m.get("temporada")) else dict(enero)
