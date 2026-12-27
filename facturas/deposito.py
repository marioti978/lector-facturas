"""Depósito digital de las cuentas anuales de una sociedad en el Registro Mercantil (modelo de PYMES).

Anexo II de la Resolución de 19 de mayo de 2026 (BOE-A-2026-11581; versión editable del Ministerio de 21-abr-2026): un ZIP llamado
RRRRRNNNNNNNNNaaaab.ZIP (código del Registro, NIF, año y un dígito libre), con los ficheros en su raíz y comprimidos con «Deflate» sin cifrar:

- DEPOSITO.XBRL: hoja de identificación, balance, pérdidas y ganancias y aplicación del resultado, en XBRL 2.1 con la taxonomía del
  PGC 2007 del ICAC (v1.7.1, de 1-ene-2025; punto de entrada pgc07-pymes-completo.xsd). Cada casilla del modelo va en el elemento que la
  taxonomía le asigna (sus ficheros «label-es-code»).
- DEPOSITO.XML: lo que no es de las cuentas (instancia de presentación, declaración medioambiental, titular real, participaciones propias
  y administradores que firman), con el esquema XSD y las claves del anexo II.
- MEMORIA.TXT: la memoria, en texto (no va en el XBRL).

La huella es el SHA-256 del ZIP en Base64; va en la certificación del acuerdo, que se firma y se presenta junto al ZIP en la sede del
Colegio de Registradores. Presentar lo hace la sociedad o su despacho: aquí solo se prepara."""

import io
import re
import zipfile
from datetime import date, timedelta
from xml.sax.saxutils import escape

from .comprobar import fecha_iso
from .cuentas_anuales import ACTIVO, PASIVO, PYG, certificacion, huella
from .importes import cantidad
from .verifactu import NO_XML

REGISTROS = {
    "01005": "Vitoria",
    "02010": "Albacete",
    "03026": "Alicante",
    "04015": "Almería",
    "05003": "Ávila",
    "06017": "Badajoz",
    "07009": "Ibiza",
    "07013": "Mahón",
    "07017": "Palma de Mallorca",
    "08005": "Barcelona",
    "09014": "Burgos",
    "10015": "Cáceres",
    "11016": "Cádiz",
    "12011": "Castellón de la Plana",
    "13013": "Ciudad Real",
    "14022": "Córdoba",
    "15021": "A Coruña",
    "15028": "Santiago de Compostela",
    "16003": "Cuenca",
    "17010": "Girona",
    "18020": "Granada",
    "19010": "Guadalajara",
    "20014": "San Sebastián",
    "21007": "Huelva",
    "22010": "Huesca",
    "23015": "Jaén",
    "24014": "León",
    "25011": "Lleida",
    "26010": "Logroño",
    "27013": "Lugo",
    "28065": "Madrid",
    "29023": "Málaga",
    "30011": "Murcia",
    "31015": "Pamplona",
    "32013": "Ourense",
    "33029": "Oviedo",
    "34009": "Palencia",
    "35009": "Las Palmas",
    "35016": "Puerto del Arrecife",
    "35018": "Puerto del Rosario",
    "36015": "Pontevedra",
    "37010": "Salamanca",
    "38004": "Santa Cruz de La Palma",
    "38013": "Santa Cruz de Tenerife",
    "38018": "San Sebastián de La Gomera",
    "38019": "Valverde",
    "39014": "Santander",
    "40008": "Segovia",
    "41021": "Sevilla",
    "42007": "Soria",
    "43017": "Tarragona",
    "44009": "Teruel",
    "45019": "Toledo",
    "46030": "Valencia",
    "47015": "Valladolid",
    "48001": "Bilbao",
    "49010": "Zamora",
    "50020": "Zaragoza",
    "51001": "Ceuta",
    "52001": "Melilla",
}

# lo que hay que escribir en «Datos del depósito» (hoja del año, clave «deposito»): (campo, texto, obligatorio)
CAMPOS = (
    ("forma", "Forma jurídica: SL, SA u otra (escrita)", True),
    ("irus", "IRUS (identificador único del Registro), si se conoce", False),
    ("domicilio", "Domicilio social", True),
    ("municipio", "Municipio", True),
    ("cp", "Código postal", True),
    ("email", "Correo electrónico", False),
    ("actividad", "Actividad principal", True),
    ("cnae", "CNAE 2025 (4 cifras)", True),
    ("registro", "Registro Mercantil (código de 5 cifras)", True),
    ("tomo", "Tomo", True),
    ("folio", "Folio", True),
    ("hoja", "Hoja registral", True),
    ("fijos", "Plantilla media fija (personas)", True),
    ("no_fijos", "Plantilla media no fija (personas)", True),
    ("fijos_h", "Fijos al cierre: hombres", True),
    ("fijos_m", "Fijos al cierre: mujeres", True),
    ("no_fijos_h", "No fijos al cierre: hombres", True),
    ("no_fijos_m", "No fijos al cierre: mujeres", True),
    ("consejo", "Miembros del órgano de administración", True),
    ("consejo_m", "…de ellos, mujeres", True),
    ("pmp", "Período medio de pago a proveedores (días)", False),
    ("paginas", "Número de páginas presentadas", True),
    ("presentante", "Presentante: nombre y apellidos", True),
    ("presentante_nif", "Presentante: DNI o NIF", True),
    ("presentante_domicilio", "Presentante: domicilio", True),
    ("presentante_cp", "Presentante: código postal", True),
    ("presentante_ciudad", "Presentante: ciudad", True),
    ("presentante_telefono", "Presentante: teléfono", False),
    ("presentante_email", "Presentante: correo electrónico", False),
)
# Y lo que certifica quien las presenta, que nadie más sabe (arts. 97 a 99, 109, 112 y 366 del Reglamento del Registro Mercantil): (campo, texto, qué se escribe:
# «» unas palabras, «texto» lo que haga falta, «fecha» o {clave: lo que se elige}, cuándo hace falta: (otro campo, los valores con que se pide) o None si siempre). Sin
# esto la certificación salía en un PDF para firmar con «[fecha]», «[unanimidad / mayoría]» y un párrafo de instrucciones
JUNTA = (
    ("junta", "Quién aprobó las cuentas", {"universal": "La junta, con todos los socios (universal)", "convocada": "La junta, convocada", "unico": "El socio único"}, None),
    ("junta_fecha", "Día en que se aprobaron", "fecha", None),
    ("junta_lugar", "Municipio donde fue", "", None),
    ("convocatoria", "Cómo se convocó: día y modo", "", ("junta", ("convocada",))),
    ("convocatoria_texto", "Texto de la convocatoria, entero", "texto", ("junta", ("convocada",))),
    ("lista", "La lista de asistentes está", {"acta": "Al principio del acta", "anejo": "En una hoja aparte, unida al acta", "fichero": "En un fichero"}, ("junta", ("convocada",))),
    ("asistencia", "Capital que asistió (%)", "", ("junta", ("convocada",))),
    ("decidio", "El socio único lo decidió", {"el": "Personalmente", "representante": "Por medio de un representante"}, ("junta", ("unico",))),
    ("votos", "Se aprobaron por", {"unanimidad": "Unanimidad", "mayoria": "Mayoría"}, ("junta", ("universal", "convocada"))),
    ("a_favor", "Capital que votó a favor (%)", "", ("votos", ("mayoria",))),
    ("acta", "El acta se aprobó", {"junta": "En la misma junta, al acabar", "interventores": "Después, por el presidente y dos socios interventores"}, ("junta", ("universal", "convocada"))),
    ("acta_fecha", "Día en que se aprobó el acta", "fecha", ("acta", ("interventores",))),
    ("certifica", "Quién certifica: nombre y apellidos (varios, con comas)", "", None),
    ("cargo", "Su cargo", {"administrador": "Administrador único", "solidario": "Administrador solidario", "mancomunados": "Administradores mancomunados",
                           "secretario": "Secretario del consejo", "socio": "Socio único"}, None),
    ("presidente", "Presidente del consejo, que da el visto bueno", "", ("cargo", ("secretario",))),
    ("expedida", "Día de la certificación", "fecha", None),
    ("auditoria", "¿Se auditan sus cuentas?", {"no": "No está obligada ni lo ha pedido la minoría", "si": "Sí"}, None),
)
TIPOS_DOC = {
    "1": "DNI",
    "2": "NIF",
    "3": "NIE",
    "4": "TIN",
    "5": "Pasaporte",
    "6": "Otro",
}

NS = {
    "xbrli": "http://www.xbrl.org/2003/instance",
    "link": "http://www.xbrl.org/2003/linkbase",
    "xlink": "http://www.w3.org/1999/xlink",
    "iso4217": "http://www.xbrl.org/2003/iso4217",
    "pgc-07-c-bs": "http://www.icac.meh.es/es/fr/gaap/pgc07/comun-base/2025-01-01",
    "pgc-07-c-ap": "http://www.icac.meh.es/es/fr/gaap/pgc07/comun-abreviadopymes/2025-01-01",
    "pgc07mc-apdo0": "http://www.icac.meh.es/es/fr/gaap/pgc07/memoria/comun/apartado0/IdentificacionGeneral/2025-01-01",
    "pgc07mc-bs": "http://www.icac.meh.es/es/fr/gaap/pgc07/memoria/comun/base/2025-01-01",
    "dgi-est-gen": "http://www.xbrl.org.es/es/2008/dgi/gp/est-gen/2025-01-01",
    "dgi-lc-es": "http://www.xbrl.org.es/es/2008/dgi/gp/lc-es/2025-01-01",
    "dgi-lc-int": "http://www.xbrl.org.es/es/2008/dgi/gp/lc-int/2025-01-01",
    "dgi-gen-ex": "http://www.xbrl.org.es/es/2008/dgi/gp/gen-ex/2025-01-01",
    "dgi-eco-bas": "http://www.xbrl.org.es/es/2008/dgi/gp/eco-bas/2025-01-01",
    "dgi-cnae-25": "http://www.xbrl.org.es/es/2008/dgi/gp/lc-cnae-2025/2025-01-01",
    "dgi-dat-inf": "http://www.xbrl.org.es/es/2008/dgi/gp/dat-inf/2025-01-01",
}
TAXONOMIA = (
    "https://www.icac.gob.es/sites/default/files/pgc2007/v171/pgc07-pymes-completo.xsd"
)
ESQUEMA_ENTIDAD = "http://www.mjusticia.gob.es/nif"  # el anexo II no fija el esquema del identificador: el NIF, como en los ejemplos del ICAC

# casilla del modelo → elemento de la taxonomía (sacado de sus ficheros label-es-code; los de comun-abreviadopymes llevan pgc-07-c-ap)
_AP = {"12390", "21360", "31290", "32390", "32590"}
ELEMENTO = {
    "11000": "ActivoNoCorriente",
    "11100": "ActivoNoCorrienteInmovilizadoIntangible",
    "11200": "ActivoNoCorrienteInmovilizadoMaterial",
    "11300": "ActivoNoCorrienteInversionesInmobiliarias",
    "11400": "ActivoNoCorrienteInversionesEmpresasGrupoEmpresasAsociadasLargoPlazo",
    "11500": "ActivoNoCorrienteInversionesFinancierasLargoPlazo",
    "11600": "ActivoNoCorrienteActivosImpuestoDiferido",
    "11700": "ActivoNoCorrienteDeudasComercialesNoCorriente",
    "12000": "ActivoCorriente",
    "12200": "ActivoCorrienteExistencias",
    "12300": "ActivoCorrienteDeudoresComercialesOtrasCuentasCobrar",
    "12380": "ActivoCorrienteDeudoresComercialesOtrasCuentasCobrarClientesVentasPrestacionesServicios",
    "12381": "ActivoCorrienteDeudoresComercialesOtrasCuentasCobrarClientesVentasPrestacionesServiciosLargoPlazo",
    "12382": "ActivoCorrienteDeudoresComercialesOtrasCuentasCobrarClientesVentasPrestacionesServiciosCortoPlazo",
    "12370": "ActivoCorrienteDeudoresComercialesOtrasCuentasCobrarAccionistasDesembolsosExigidos",
    "12390": "ActivoCorrienteDeudoresComercialesOtrasCuentasCobrarOtrosDeudores",
    "12400": "ActivoCorrienteInversionesEmpresasGrupoEmpresasAsociadasCortoPlazo",
    "12500": "ActivoCorrienteInversionesFinancierasCortoPlazo",
    "12600": "ActivoCorrientePeriodificacionesCortoPlazo",
    "12700": "ActivoCorrienteEfectivoOtrosActivosLiquidosEquivalentes",
    "10000": "TotalActivo",
    "20000": "PatrimonioNeto",
    "21000": "PatrimonioNetoFondosPropios",
    "21100": "PatrimonioNetoFondosPropiosCapital",
    "21110": "PatrimonioNetoFondosPropiosCapitalEscriturado",
    "21120": "PatrimonioNetoFondosPropiosCapitalNoExigido",
    "21200": "PatrimonioNetoFondosPropiosPrimaEmision",
    "21300": "PatrimonioNetoFondosPropiosReservas",
    "21350": "PatrimonioNetoFondosPropiosReservasReservaCapitalizacion",
    "21360": "PatrimonioNetoFondosPropiosReservasOtrasReservas",
    "21400": "PatrimonioNetoFondosPropiosAccionesParticipacionesPatrimonioPropias",
    "21500": "PatrimonioNetoFondosPropiosResultadosEjerciciosAnteriores",
    "21600": "PatrimonioNetoFondosPropiosOtrasAportacionesSocios",
    "21700": "PatrimonioNetoFondosPropiosResultadoEjercicio",
    "21800": "PatrimonioNetoFondosPropiosDividendoCuenta",
    "22000": "PatrimonioNetoAjustesCambioValor",
    "23000": "PatrimonioNetoSubvencionesDonacionesLegadosRecibidos",
    "31000": "PasivoNoCorriente",
    "31100": "PasivoNoCorrienteProvisionesLargoPlazo",
    "31200": "PasivoNoCorrienteDeudasLargoPlazo",
    "31220": "PasivoNoCorrienteDeudasLargoPlazoDeudasEntidadesCredito",
    "31230": "PasivoNoCorrienteDeudasLargoPlazoAcreedoresArrendamientoFinanciero",
    "31290": "PasivoNoCorrienteDeudasLargoPlazoOtrasDeudas",
    "31300": "PasivoNoCorrienteDeudasEmpresasGrupoEmpresasAsociadasLargoPlazo",
    "31400": "PasivoNoCorrientePasivosImpuestoDiferido",
    "31500": "PasivoNoCorrientePeriodificacionesLargoPlazo",
    "31600": "PasivoNoCorrienteAcreedoresComercialesNoCorrientes",
    "31700": "PasivoNoCorrienteDeudaCaracteristicasEspecialesLargoPlazo",
    "32000": "PasivoCorriente",
    "32200": "PasivoCorrienteProvisionesCortoPlazo",
    "32300": "PasivoCorrienteDeudasCortoPlazo",
    "32320": "PasivoCorrienteDeudasCortoPlazoDeudasEntidadesCredito",
    "32330": "PasivoCorrienteDeudasCortoPlazoAcreedoresArrendamientoFinanciero",
    "32390": "PasivoCorrienteDeudasCortoPlazoOtrasDeudas",
    "32400": "PasivoCorrienteDeudasEmpresasGrupoEmpresasAsociadas",
    "32500": "PasivoCorrienteAcreedoresComercialesOtrasCuentasPagar",
    "32580": "PasivoCorrienteAcreedoresComercialesOtrasCuentasPagarProveedores",
    "32581": "PasivoCorrienteAcreedoresComercialesOtrasCuentasPagarProveedoresLargoPlazo",
    "32582": "PasivoCorrienteAcreedoresComercialesOtrasCuentasPagarProveedoresCortoPlazo",
    "32590": "PasivoCorrienteAcreedoresComercialesOtrasCuentasPagarOtrosAcreedores",
    "32600": "PasivoCorrientePeriodificacionesCortoPlazo",
    "32700": "PasivoCorrienteDeudasCaracteristicasEspecialesCortoPlazo",
    "30000": "PatrimonioNetoPasivoTotal",
    "40100": "PerdidasGananciasOperacionesContinuadasImporteNetoCifraNegocios",
    "40200": "PerdidasGananciasOperacionesContinuadasVariacionExistenciasProductosTerminadosProductosCursoFabricacion",
    "40300": "PerdidasGananciasOperacionesContinuadasTrabajosRealizadosEmpresaActivo",
    "40400": "PerdidasGananciasOperacionesContinuadasAprovisionamientos",
    "40500": "PerdidasGananciasOperacionesContinuadasOtrosIngresosExplotacion",
    "40600": "PerdidasGananciasOperacionesContinuadasGestionPersonal",
    "40700": "PerdidasGananciasOperacionesContinuadasOtrosGastosExplotacion",
    "40800": "PerdidasGananciasOperacionesContinuadasAmortizacionInmovilizado",
    "40900": "PerdidasGananciasOperacionesContinuadasImputacionSubvencionesInmovilizadoNoFinancieroOtras",
    "41000": "PerdidasGananciasOperacionesContinuadasExcesosProvisiones",
    "41100": "PerdidasGananciasOperacionesContinuadasDeterioroResultadoEnajenacionesInmovilizado",
    "41300": "PerdidasGananciasOtrosResultados",
    "49100": "PerdidasGananciasResultadoExplotacion",
    "41400": "PerdidasGananciasOperacionesContinuadasIngresosFinancieros",
    "41500": "PerdidasGananciasOperacionesContinuadasGastosFinancieros",
    "41600": "PerdidasGananciasOperacionesContinuadasVariacionValorRazonableInstrumentosFinancieros",
    "41700": "PerdidasGananciasOperacionesContinuadasDiferenciasCambio",
    "41800": "PerdidasGananciasOperacionesContinuadasDeterioroResultadoEnajenacionesInstrumentosFinancieros",
    "42100": "PerdidasGananciasOperacionesContinuadasOtrosIngresosGastosCaracterFinanciero",
    "49200": "PerdidasGananciasResultadoFinanciero",
    "49300": "PerdidasGananciasResultadoAntesImpuestos",
    "41900": "PerdidasGananciasOperacionesContinuadasImpuestosSobreBeneficios",
    "49500": "PerdidasGananciasResultadoEjercicio",
}
APLICACION = {
    "121": "AplicacionResultadosPropuestaAplicacionACompensacionPerdidasEjerciciosAnteriores",
    "112": "AplicacionResultadosPropuestaResultadoAplicacionAReservaLegal",
    "113": "AplicacionResultadosPropuestaAplicacionAReservasVoluntarias",
    "1148": "AplicacionResultadosPropuestaAplicacionAReservasEspeciales",
    "1149": "AplicacionResultadosPropuestaAplicacionAReservasEspeciales",
    "526": "AplicacionResultadosPropuestaAplicacionADividendos",
    "120": "AplicacionResultadosPropuestaAplicacionARemanenteYOtros",
}
# las que la taxonomía no deja negativas (minInclusive 0) y que más pueden salir así con datos incompletos
NO_NEGATIVOS = ("12700", "12382", "12390", "11200")
SIEMPRE = {
    "10000",
    "30000",
    "20000",
    "21000",
    "49500",
    "49300",
}  # totales que se dan aunque sean cero


class Incompleto(Exception):
    """Faltan datos para el depósito: el texto dice cuáles."""


class Pendiente(Incompleto):
    """Se puede hacer, pero en ese año queda algo por mirar que puede cambiar las cuentas: `cosas`, [{«texto», «donde»}]. Se hace si una persona lo confirma."""

    def __init__(self, cosas):
        super().__init__("Antes del depósito queda algo por mirar que puede cambiar las cuentas: " + " ".join(x["texto"] for x in cosas))
        self.cosas = cosas


def _n(v):
    return f"{v + 0:.2f}"


def leer_datos(crudo, año=None):
    """(datos limpios, [lo que falta]) de lo escrito en «Datos del depósito»."""
    d = {k: str((crudo or {}).get(k, "")).strip()[:200] for k, *_ in (*CAMPOS, *JUNTA)}
    d |= {k: "\n".join(x for r in str((crudo or {}).get(k, "")).splitlines() if (x := " ".join(r.split())))[:3000] for k, _, que, _ in JUNTA if que == "texto"}
    d["titulares"] = [
        {
            k: str(t.get(k, "")).strip()[:100]
            for k in (
                "nombre",
                "tipo_doc",
                "doc",
                "pais_doc",
                "nacimiento",
                "nacionalidad",
                "residencia",
                "directa",
                "indirecta",
            )
        }
        for t in ((crudo or {}).get("titulares") or [])[:3]
        if isinstance(t, dict) and str(t.get("nombre", "")).strip()
    ]
    d["administradores"] = [
        str(x).strip()[:120]
        for x in ((crudo or {}).get("administradores") or [])[:10]
        if str(x).strip()
    ]
    d["actualizacion"] = str((crudo or {}).get("actualizacion") or "1")
    falta = [texto for k, texto, obligatorio in CAMPOS if obligatorio and not d[k]]
    if d["forma"] and d["forma"].upper() not in ("SL", "SA") and len(d["forma"]) < 3:
        falta.append("Forma jurídica: SL, SA o el nombre de la otra forma")
    if d["registro"] and d["registro"] not in REGISTROS:
        falta.append("Registro Mercantil: no es un código de la lista del anexo II")
    if d["cp"] and not re.fullmatch(r"\d{5}", d["cp"]):
        falta.append("Código postal: 5 cifras")
    if d["cnae"] and not re.fullmatch(r"\d{4}", d["cnae"]):
        falta.append("CNAE 2025: 4 cifras")
    for k in (
        "fijos",
        "no_fijos",
        "fijos_h",
        "fijos_m",
        "no_fijos_h",
        "no_fijos_m",
        "consejo",
        "consejo_m",
        "paginas",
        "pmp",
    ):
        if d[k] and not re.fullmatch(r"\d+([.,]\d+)?", d[k]):
            falta.append(f"{dict((c, t) for c, t, _ in CAMPOS)[k]}: un número")
    if (
        d["consejo"]
        and d["consejo_m"]
        and d["consejo_m"].isdigit()
        and d["consejo"].isdigit()
        and int(d["consejo_m"]) > int(d["consejo"])
    ):
        falta.append(
            "Mujeres en el órgano de administración: no pueden ser más que los miembros"
        )
    if not d["administradores"]:
        falta.append("Administradores que firman las cuentas")
    if not d["titulares"]:
        falta.append(
            "Titular real: al menos una persona (si nadie pasa del 25 %, los administradores como titular real asimilado)"
        )
    return d, falta + _leer_junta(d, año)


def _leer_junta(d, año=None):
    """[lo que falta o no puede ser] de lo que se certifica. Lo que no hace falta por lo que se ha elegido (la convocatoria de una junta universal) se queda en blanco."""
    falta = []
    for k, texto, que, cuando in JUNTA:
        if cuando and d[cuando[0]] not in cuando[1]:
            d[k] = ""
            continue
        if isinstance(que, dict) and d[k] not in que:
            d[k] = ""
        elif que == "fecha" and d[k]:
            d[k] = fecha_iso(d[k]) or ""
        if not d[k]:
            falta.append(texto)
    for k in ("asistencia", "a_favor"):
        if d[k] and not (0 < (cantidad(d[k]) or 0) <= 100):
            falta.append(f"{dict((x[0], x[1]) for x in JUNTA)[k]}: un número hasta 100")
    aprobadas, acta, expedida = d["junta_fecha"], d["acta_fecha"] or d["junta_fecha"], d["expedida"]
    if aprobadas and año and aprobadas[:4] <= str(año):
        falta.append(f"Día en que se aprobaron: las cuentas de {año} se aprueban después de acabar el año")
    if acta and aprobadas and not (aprobadas <= acta <= (date.fromisoformat(aprobadas) + timedelta(days=15)).isoformat()):
        falta.append("Día en que se aprobó el acta: en los quince días siguientes a la junta (art. 202.2 de la Ley de Sociedades de Capital)")
    if expedida and acta and expedida < acta:
        falta.append("Día de la certificación: después de aprobarse el acta (art. 109.4 del Reglamento del Registro Mercantil)")
    if d["cargo"] == "socio" and d["junta"] and d["junta"] != "unico":
        falta.append("Su cargo: el socio único solo certifica lo que ha decidido él (art. 109.3 del Reglamento del Registro Mercantil)")
    if d["auditoria"] == "si":
        falta.append("Las cuentas auditadas se depositan con el informe del auditor (art. 366 del Reglamento del Registro Mercantil), y aquí no se prepara: hazlo con el programa del "
                     "Colegio de Registradores")
    return falta


def _num(v):
    return float(str(v).replace(",", ".")) if str(v).strip() else 0.0


def xbrl(ca, d):
    """DEPOSITO.XBRL (bytes)."""
    año, nif, nombre = (
        ca["año"],
        ca["negocio"].get("nif", ""),
        ca["negocio"].get("nombre", ""),
    )
    ent = f'<xbrli:entity><xbrli:identifier scheme="{ESQUEMA_ENTIDAD}">{escape(nif)}</xbrli:identifier></xbrli:entity>'
    años = [año] + ([año - 1] if ca["anterior"] else [])

    def inicio(a):  # el ejercicio en que se constituye la sociedad empieza ese día, no el 1 de enero
        nace = str(ca.get("constitucion") or "")
        return nace if re.fullmatch(rf"{a}-\d\d-\d\d", nace) else f"{a}-01-01"

    ctx = []
    for a in años:
        ctx.append(
            f'<xbrli:context id="I{a}">{ent}<xbrli:period><xbrli:instant>{a}-12-31</xbrli:instant></xbrli:period></xbrli:context>'
        )
        ctx.append(
            f'<xbrli:context id="D{a}">{ent}<xbrli:period><xbrli:startDate>{inicio(a)}</xbrli:startDate><xbrli:endDate>{a}-12-31</xbrli:endDate>'
            "</xbrli:period></xbrli:context>"
        )
    hechos = []
    de_balance = {c for c, _, _ in ACTIVO + PASIVO}
    for a, cifras in ((año, ca["actual"]), (año - 1, ca["anterior"])):
        if cifras is None:
            continue
        for c, _, _ in ACTIVO + PASIVO + PYG:
            v = cifras.get(c, 0)
            if not v and c not in SIEMPRE:
                continue
            pre = "pgc-07-c-ap" if c in _AP else "pgc-07-c-bs"
            hechos.append(
                f'<{pre}:{ELEMENTO[c]} decimals="2" contextRef="{"I" if c in de_balance else "D"}{a}" unitRef="euro">{_n(v)}</{pre}:{ELEMENTO[c]}>'
            )
    # hoja de identificación (como en el ejemplo de pymes del ICAC)
    D = f'contextRef="D{año}"'
    forma = d["forma"].upper()
    lfc = (
        "<dgi-lc-es:Xcode_LFC.001 %s>001</dgi-lc-es:Xcode_LFC.001>" % D
        if forma == "SA"
        else "<dgi-lc-es:Xcode_LFC.023 %s>023</dgi-lc-es:Xcode_LFC.023>" % D
        if forma == "SL"
        else f"<dgi-gen-ex:OthersLegalForm {D}>{escape(d['forma'])}</dgi-gen-ex:OthersLegalForm>"
    )
    ident = [
        f"<dgi-lc-es:Xcode_IDC.NIF {D}>NIF</dgi-lc-es:Xcode_IDC.NIF>",
        f"<dgi-est-gen:IdentifierValue {D}>{escape(nif)}</dgi-est-gen:IdentifierValue>",
        lfc,
    ]
    if d["irus"]:
        ident.append(
            f"<dgi-lc-es:Xcode_IDC.IRUS {D}>{escape(d['irus'])}</dgi-lc-es:Xcode_IDC.IRUS>"
        )
    ident += [
        f"<dgi-lc-es:Xcode_NMT.DS {D}>DS</dgi-lc-es:Xcode_NMT.DS>",
        f"<dgi-est-gen:LegalNameValue {D}>{escape(nombre)}</dgi-est-gen:LegalNameValue>",
        f"<dgi-lc-es:Xcode_ADL.01 {D}>01</dgi-lc-es:Xcode_ADL.01>",
        f"<dgi-est-gen:AddressLine {D}>{escape(d['domicilio'])}</dgi-est-gen:AddressLine>",
        f"<dgi-est-gen:MunicipalityName {D}>{escape(d['municipio'])}</dgi-est-gen:MunicipalityName>",
        f"<dgi-lc-es:Xcode_RCI.{d['cp'][:2]} {D}>{d['cp'][:2]}</dgi-lc-es:Xcode_RCI.{d['cp'][:2]}>",
        f"<dgi-est-gen:ZipPostalCode {D}>{d['cp']}</dgi-est-gen:ZipPostalCode>",
    ]
    if d["email"]:
        ident += [
            f"<dgi-lc-int:Xcode_UN3155.EM {D}>EM</dgi-lc-int:Xcode_UN3155.EM>",
            f"<pgc07mc-apdo0:CommunicationValueEMail {D}>{escape(d['email'])}</pgc07mc-apdo0:CommunicationValueEMail>",
        ]
    pure = 'unitRef="pure" decimals="0"'
    hechos.append(
        "<pgc07mc-apdo0:IdentificacionEmpresaTupla>"
        + "".join(ident)
        + "</pgc07mc-apdo0:IdentificacionEmpresaTupla>"
    )
    hechos.append(
        f"<pgc07mc-apdo0:ActividadTupla><dgi-eco-bas:ActivityDescription {D}>{escape(d['actividad'])}</dgi-eco-bas:ActivityDescription>"
        f"<dgi-eco-bas:ActivityCodeCNAE2025><dgi-cnae-25:Xcode_ACC.CNAE25.{d['cnae']} {D}>{d['cnae']}</dgi-cnae-25:Xcode_ACC.CNAE25.{d['cnae']}>"
        "</dgi-eco-bas:ActivityCodeCNAE2025></pgc07mc-apdo0:ActividadTupla>"
    )
    hechos.append(
        f"<dgi-eco-bas:NumeroMujeresOrganoAdministracion {D} {pure}>{int(_num(d['consejo_m']))}</dgi-eco-bas:NumeroMujeresOrganoAdministracion>"
    )
    hechos.append(
        f"<dgi-eco-bas:NumeroTotalMiembrosOrganoAdministracion {D} {pure}>{int(_num(d['consejo']))}</dgi-eco-bas:NumeroTotalMiembrosOrganoAdministracion>"
    )
    hechos.append(
        "<pgc07mc-apdo0:PersonalAsalariadoTupla><pgc07mc-apdo0:NumeroMediopersonasEmpleadasCursoEjercicioTipoContratoEmpleoDiscapacidad>"
        f'<dgi-eco-bas:PermanentContractTotal {D} unitRef="pure" decimals="2">{_n(_num(d["fijos"]))}</dgi-eco-bas:PermanentContractTotal>'
        f'<dgi-eco-bas:TemporaryContractTotal {D} unitRef="pure" decimals="2">{_n(_num(d["no_fijos"]))}</dgi-eco-bas:TemporaryContractTotal>'
        "</pgc07mc-apdo0:NumeroMediopersonasEmpleadasCursoEjercicioTipoContratoEmpleoDiscapacidad>"
        "<pgc07mc-apdo0:PersonalAsalariadoTerminoEjercicioTipoContratoSexo><pgc07mc-apdo0:PersonalAsalariadoTerminoEjercicioTipoContratoFijo>"
        f"<dgi-eco-bas:Male {D} {pure}>{int(_num(d['fijos_h']))}</dgi-eco-bas:Male><dgi-eco-bas:Female {D} {pure}>{int(_num(d['fijos_m']))}</dgi-eco-bas:Female>"
        "</pgc07mc-apdo0:PersonalAsalariadoTerminoEjercicioTipoContratoFijo><pgc07mc-apdo0:PersonalAsalariadoTerminoEjercicioTipoContratoNoFijo>"
        f"<dgi-eco-bas:Male {D} {pure}>{int(_num(d['no_fijos_h']))}</dgi-eco-bas:Male><dgi-eco-bas:Female {D} {pure}>{int(_num(d['no_fijos_m']))}</dgi-eco-bas:Female>"
        "</pgc07mc-apdo0:PersonalAsalariadoTerminoEjercicioTipoContratoNoFijo></pgc07mc-apdo0:PersonalAsalariadoTerminoEjercicioTipoContratoSexo>"
        "</pgc07mc-apdo0:PersonalAsalariadoTupla>"
    )
    hechos.append(
        f"<pgc07mc-apdo0:PresentacionCuentasTupla><dgi-dat-inf:FinancialStatementsOpeningDate {D}>{inicio(año)}</dgi-dat-inf:FinancialStatementsOpeningDate>"
        f"<dgi-dat-inf:FinancialStatementsClosingDate {D}>{año}-12-31</dgi-dat-inf:FinancialStatementsClosingDate>"
        f"<dgi-dat-inf:TotalPagesPresented {D} {pure}>{int(_num(d['paginas']))}</dgi-dat-inf:TotalPagesPresented></pgc07mc-apdo0:PresentacionCuentasTupla>"
    )
    hechos.append(
        f"<pgc07mc-apdo0:UnidadesTupla><dgi-lc-es:Xcode_COT.01 {D}>01</dgi-lc-es:Xcode_COT.01></pgc07mc-apdo0:UnidadesTupla>"
    )
    if d["pmp"]:
        hechos.append(
            f'<pgc07mc-bs:PeriodoMedioPagoPeriodoMedioPagoProveedores {D} unitRef="pure" decimals="2">{_n(_num(d["pmp"]))}'
            "</pgc07mc-bs:PeriodoMedioPagoPeriodoMedioPagoProveedores>"
        )
    # aplicación del resultado (solo con beneficio: con pérdidas, la base de reparto va vacía)
    resultado = ca["actual"].get("49500", 0)
    if resultado > 0:
        eu = f'{D} unitRef="euro" decimals="2"'
        hechos.append(
            f"<pgc07mc-bs:AplicacionResultadosBaseRepartoResultadoSaldoCuentaPerdidasGanancias {eu}>{_n(resultado)}"
            "</pgc07mc-bs:AplicacionResultadosBaseRepartoResultadoSaldoCuentaPerdidasGanancias>"
        )
        hechos.append(
            f"<pgc07mc-bs:AplicacionResultadosBaseTotalBaseRepartoResultadoTotalAplicacion {eu}>{_n(resultado)}"
            "</pgc07mc-bs:AplicacionResultadosBaseTotalBaseRepartoResultadoTotalAplicacion>"
        )
        por_elemento = {}  # la reserva de capitalización y la de nivelación van juntas en «a reservas especiales»
        for _, cuenta, importe in ca["aplicacion"]:
            por_elemento[APLICACION[cuenta]] = round(por_elemento.get(APLICACION[cuenta], 0) + importe, 2)
        for elemento, importe in por_elemento.items():
            hechos.append(f"<pgc07mc-bs:{elemento} {eu}>{_n(importe)}</pgc07mc-bs:{elemento}>")
        hechos.append(
            f"<pgc07mc-bs:AplicacionResultadosPropuestaAplicacionATotalAplicacionTotalBaseReparto {eu}>{_n(resultado)}"
            "</pgc07mc-bs:AplicacionResultadosPropuestaAplicacionATotalAplicacionTotalBaseReparto>"
        )
    espacios = " ".join(f'xmlns:{p}="{u}"' for p, u in NS.items())
    return NO_XML.sub(
        " ",  # lo pegado de Word trae a veces un carácter de control, que un XML no admite
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"<xbrli:xbrl {espacios}>\n"
        f'<link:schemaRef xlink:type="simple" xlink:href="{TAXONOMIA}"/>\n'
        + "\n".join(ctx)
        + "\n"
        '<xbrli:unit id="euro"><xbrli:measure>iso4217:EUR</xbrli:measure></xbrli:unit>\n'
        '<xbrli:unit id="pure"><xbrli:measure>xbrli:pure</xbrli:measure></xbrli:unit>\n'
        + "\n".join(hechos)
        + "\n</xbrli:xbrl>\n"
    ).encode()


def claves(ca, d):
    """{código: valor} de DEPOSITO.XML: instancia (PR), medioambiente (IMA), titular real (TR), participaciones propias (A1) y firmantes (H)."""
    año, nif = ca["año"], ca["negocio"].get("nif", "")
    # codificación de documentos (nota 1): balance, pyg y memoria de pymes; hoja de identificación; autocartera; certificación; euros;
    # sin otros; declaración medioambiental; titular real
    codigo = (
        "333"
        + "00"
        + "1"
        + "0"
        + "0"
        + "1"
        + "0"
        + "0"
        + "1"
        + "E"
        + "00"
        + "0"
        + "1"
        + "0"
        + "1"
        + "0"
        + "0"
        + "0"
        + "0"
        + "0"
    )
    k = {
        8081001: REGISTROS.get(d["registro"], ""),
        8081002: d["tomo"],
        8081003: d["folio"],
        8081004: d["hoja"],
        8080030: "31",
        8080020: "12",
        8080190: str(año),
        8080839: "0",
        8080850: "1",
        8080851: "1",
        8080852: "1",
        8080800: "1",
        8080819: "1",
        8080827: "1",
        8080809: "1",
        8080811: "1",
        8080812: "0",
        8080814: "0",
        8081010: codigo,
        8081201: d["presentante"],
        8081202: d["presentante_nif"],
        8081203: d["presentante_domicilio"],
        8081205: d["presentante_cp"],
        8081204: d["presentante_ciudad"],
        8081206: d["presentante_cp"][:2],
        8081208: d["presentante_telefono"],
        8081209: d["presentante_email"],
        8081997: nif.replace(" ", "")[:3] + f"3112{str(año)[2:]}",
        8099000: "1",  # no hay información medioambiental que dar
        8009050: "1",  # sin operaciones con participaciones propias
        8080828: "1",
        8080829: "1",
        8234001: d["actualizacion"],
    }
    for i, t in enumerate(d["titulares"]):
        base = 8230001 + 10 * i
        for n, campo in enumerate(
            (
                "nombre",
                "pais_doc",
                "tipo_doc",
                "doc",
                "nacimiento",
                "nacionalidad",
                "residencia",
                "directa",
                "indirecta",
            )
        ):
            v = t[campo]
            if campo == "nacimiento" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", v):
                v = date.fromisoformat(v).strftime("%d.%m.%Y")
            if campo in ("directa", "indirecta"):
                v = _n(_num(v)) if v else ""
            k[base + n] = v
    for i, a in enumerate(d["administradores"]):
        k[8091001 + i] = a
    return {c: v for c, v in k.items() if v != ""}


def xml(ca, d):
    """DEPOSITO.XML (bytes)."""
    filas = "".join(
        f"<Clave><Codigo>{c}</Codigo><Valor>{escape(str(v))}</Valor></Clave>"
        for c, v in sorted(claves(ca, d).items())
    )
    return NO_XML.sub(
        " ",
        '<?xml version="1.0" encoding="UTF-8"?>\n<Esquema><Cabecera>'
        f"<CIF>{escape(ca['negocio'].get('nif', ''))}</CIF><RazonSocial>{escape(ca['negocio'].get('nombre', ''))}</RazonSocial>"
        f"<TipoCuestionario>Pymes</TipoCuestionario><IdiomaCuestionario>Castellano</IdiomaCuestionario><MemoriaNormalizada>false</MemoriaNormalizada>"
        f"<Ejercicio>{ca['año']}</Ejercicio></Cabecera><Claves>{filas}</Claves></Esquema>\n"
    ).encode()


def memoria_txt(ca):
    """MEMORIA.TXT, en Windows-1252 como admite el anexo II."""
    texto = f"MEMORIA DE PYMES DEL EJERCICIO {ca['año']}\n{ca['negocio'].get('nombre', '')} (NIF {ca['negocio'].get('nif', '')})\n\n"
    texto += "\n\n".join(f"{t}\n{x}" for t, x in ca["memoria"])
    if sin := huecos(ca["memoria"]):
        raise Incompleto(f"La memoria tiene apartados por completar o revisar (lo que va entre corchetes): {'; '.join(f'«{t}»' for t in sin)}. Complétala antes de preparar "
                         "el depósito.")
    return texto.replace("\n", "\r\n").encode("cp1252", errors="replace")


_IMPORTE = re.compile(r"-?\d{1,3}(?:\.\d{3})*,\d{2}")  # como los escribe el borrador de la memoria: 1.234,56


def borrador_memoria(b, año):
    """El borrador de la memoria que escribe el programa con las cuentas de ahora ([] si este negocio no tiene cuentas anuales)."""
    from .cuentas_anuales import preparar as cuentas
    from .partidas import NoSeLleva

    try:
        return [list(x) for x in cuentas(b, año)["memoria"]]
    except (NoSeLleva, TypeError, KeyError):
        return []


def memoria_de(hoja, borrador):
    """([[apartado, texto]], [los apartados que ha escrito una persona]): la memoria de ese año. Un apartado que se guardó tal como lo escribió el programa no es de nadie y sigue
    al borrador de ahora: guardado como texto final, seguía diciendo «con domicilio en [completar]» después de escribir el domicilio."""
    final, con = dict(map(tuple, hoja.get("memoria_final") or [])), dict(map(tuple, hoja.get("memoria_borrador") or []))
    suyos = [t for t, x in borrador if t in final and final[t] not in (x, con.get(t))]
    return [[t, final[t] if t in suyos else x] for t, x in borrador], suyos


def con_su_borrador(hoja, memoria, borrador):
    """Lo que se guarda en la hoja del año con la memoria final, o con los apartados de ella que llegan: cada uno lleva al lado el borrador con que se escribió (el de
    ahora si su texto cambia; el que tenía, si sigue igual), para saber después si es de una persona (`memoria_de`) y si sus cifras se han quedado viejas (`memoria_vieja`)."""
    if not borrador:  # ese año no tiene cuentas anuales de donde sacarlo
        return {"memoria_final": memoria, "memoria_borrador": [[t, ""] for t, _ in memoria]}
    era, con = dict(map(tuple, hoja.get("memoria_final") or [])), dict(map(tuple, hoja.get("memoria_borrador") or []))
    llega, seguia = dict(map(tuple, memoria)), dict(map(tuple, memoria_de(hoja, borrador)[0]))
    sale = [[t, ahora if (x := llega.get(t, seguia[t])) == con.get(t) else x, ahora] for t, ahora in borrador]
    return {"memoria_final": [[t, x] for t, x, _ in sale], "memoria_borrador": [[t, con[t] if t in con and era.get(t) == x else ahora] for t, x, ahora in sale]}


def huecos(memoria):
    """Los apartados de la memoria con algo por completar o revisar, que va entre corchetes."""
    return [t for t, x in memoria if "[completar" in x or "[revisar" in x]


def falta_memoria(hoja, borrador):
    """[lo que le falta a la memoria de ese año para depositarla]: los huecos por completar y las cifras que las cuentas ya no dicen."""
    sin = huecos(memoria_de(hoja, borrador)[0])
    vieja = memoria_vieja(hoja, borrador)
    return [f"Memoria: hay algo entre corchetes por completar o revisar en {'; '.join(f'«{t}»' for t in sin)}"] * bool(sin) + [vieja] * bool(vieja)


def memoria_vieja(hoja, borrador):
    """Aviso («» si no hay nada) de las cifras de la memoria guardada que las cuentas ya no dicen: un importe que estaba en el borrador con
    que se escribió el apartado, no está en el borrador de ahora y sigue en el texto guardado. Las cuentas han cambiado después (una
    factura más, un ajuste) y la memoria iría al Registro con unas cifras y el balance con otras."""
    con, ahora, sale = dict(map(tuple, hoja.get("memoria_borrador") or [])), dict(map(tuple, borrador)), []
    suyos = memoria_de(hoja, borrador)[1]  # los demás siguen al borrador de ahora
    for t, x in hoja.get("memoria_final") or []:
        if t not in suyos:
            continue
        antes, hoy, suyo = (list(dict.fromkeys(_IMPORTE.findall(y))) for y in (con.get(t, ""), ahora.get(t, ""), x))
        viejos = [n for n in antes if n not in hoy and n in suyo]
        if viejos:
            nuevos = [n for n in hoy if n not in antes]
            sale.append(f"«{t}» dice {', '.join(viejos)} €" + (f" (el borrador de ahora: {', '.join(nuevos)} €)" if nuevos else ""))
    if not sale:
        return ""
    return ("La memoria guardada lleva cifras que las cuentas ya no dicen, porque han cambiado desde que se escribió: " + "; ".join(sale)
            + ". Corrige esos apartados en la memoria y guárdala.")


def nombre_zip(d, nif, año, digito="1"):
    return f"{d['registro']}{nif.replace(' ', '').upper():0>9}{año}{digito}.ZIP"


def preparar(b, año, carpeta, memoria=None, con_pendientes=False):
    """Hace el ZIP del depósito y la certificación en PDF en `carpeta`. Devuelve {"zip", "huella", "certificacion"}.
    `memoria`: el texto final de la memoria, si se ha completado fuera ([(apartado, texto)]); si no, la del borrador, que debe estar completa.
    Con algo por mirar en ese año (facturas sin revisar, el banco sin extracto…), `Pendiente`, salvo `con_pendientes`: decía «Hecho: fírmala y preséntala» con facturas
    del año fuera de las cuentas."""
    from .cuentas_anuales import preparar as cuentas
    from .version import Caducada, comprobar

    try:
        comprobar()
    except Caducada as e:
        raise Incompleto(str(e)) from None
    ca = cuentas(b, año)
    if ca["errores"]:
        raise Incompleto("Las cuentas no cuadran: " + "; ".join(ca["errores"]))
    negativos = [c for cifras in (ca["actual"], ca["anterior"] or {}) for c in NO_NEGATIVOS if cifras.get(c, 0) < 0]
    if negativos:
        raise Incompleto(f"Hay casillas que no pueden ser negativas ({', '.join(sorted(set(negativos)))}): el efectivo negativo suele ser falta "
                         "del extracto del banco o de su saldo de apertura.")
    d, falta = leer_datos(b.hoja(año).get("deposito"), año)
    if falta:
        raise Incompleto("Faltan datos del depósito: " + "; ".join(falta) + ".")
    if not memoria and (vieja := memoria_vieja(b.hoja(año), ca["memoria"])):
        raise Incompleto(vieja)
    ca["memoria"] = memoria or memoria_de(b.hoja(año), ca["memoria"])[0]
    escrita = memoria_txt(ca)
    if ca["pendiente"] and not con_pendientes:
        raise Pendiente(ca["pendiente"])
    nif = ca["negocio"].get("nif", "")
    zf = carpeta / nombre_zip(d, nif, año)
    buf = io.BytesIO()
    with zipfile.ZipFile(
        buf, "w", compression=zipfile.ZIP_DEFLATED
    ) as z:  # ZIP 2.0, «Deflate» normal, sin carpetas ni cifrado
        for nombre, contenido in (
            ("DEPOSITO.XBRL", xbrl(ca, d)),
            ("DEPOSITO.XML", xml(ca, d)),
            ("MEMORIA.TXT", escrita),
        ):
            info = zipfile.ZipInfo(nombre, date_time=(año + 1, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            z.writestr(info, contenido)
    zf.write_bytes(buf.getvalue())
    h = huella(zf)
    cert = carpeta / f"Certificacion {año}.pdf"
    cert.write_bytes(pdf_texto(certificacion(ca, d, h)))
    return {"zip": zf, "huella": h, "certificacion": cert}


def pdf_texto(texto):
    """Un PDF sencillo (A4, Helvetica, Windows-1252) con el texto partido en líneas y páginas: para la certificación, que luego se firma."""
    lineas = []
    for parrafo in texto.split("\n"):
        palabras, actual = parrafo.split(" "), ""
        for p in palabras:
            if len(actual) + len(p) + 1 > 95:
                lineas.append(actual)
                actual = p
            else:
                actual = f"{actual} {p}".strip()
        lineas.append(actual)
    paginas = [lineas[i : i + 52] for i in range(0, len(lineas), 52)] or [[]]

    def esc(s):
        return (
            s.encode("cp1252", errors="replace")
            .replace(b"\\", b"\\\\")
            .replace(b"(", b"\\(")
            .replace(b")", b"\\)")
        )

    objetos = [
        b"<</Type/Catalog/Pages 2 0 R>>",
        None,
        b"<</Type/Font/Subtype/Type1/BaseFont/Helvetica/Encoding/WinAnsiEncoding>>",
    ]
    hijas = []
    for pag in paginas:
        flujo = (
            b"BT /F1 10 Tf 14 TL 56 790 Td "
            + b" ".join(b"(" + esc(l) + b") Tj T*" for l in pag)
            + b" ET"
        )
        objetos.append(b"<</Length %d>>stream\n%s\nendstream" % (len(flujo), flujo))
        objetos.append(
            b"<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents %d 0 R/Resources<</Font<</F1 3 0 R>>>>>>"
            % (len(objetos))
        )
        hijas.append(len(objetos))
    objetos[1] = b"<</Type/Pages/Kids[%s]/Count %d>>" % (
        b" ".join(b"%d 0 R" % h for h in hijas),
        len(hijas),
    )
    sale, donde = b"%PDF-1.4\n", []
    for i, o in enumerate(objetos, 1):
        donde.append(len(sale))
        sale += b"%d 0 obj%s endobj\n" % (i, o)
    tabla = b"".join(b"%010d 00000 n \n" % x for x in donde)
    return (
        sale
        + b"xref\n0 %d\n0000000000 65535 f \n" % (len(objetos) + 1)
        + tabla
        + b"trailer<</Size %d/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF"
        % (len(objetos) + 1, len(sale))
    )
