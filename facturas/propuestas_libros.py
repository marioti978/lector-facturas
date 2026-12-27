"""Propuestas del agente para los libros: un gasto sin factura en un trimestre, el tipo de gasto de un proveedor y el alta de un bien de
inversión. Lo usa `propuestas.Propuestas`; aquí solo está qué se comprueba al proponer, qué estado se vigila y cómo se aplica.

Se aplican escribiendo lo mismo que escribiría una persona en «Trimestre» o en «Año» (la hoja del año y la lista de bienes, con su
versión), así que la pantalla y los libros los tratan igual que lo escrito a mano."""

import hashlib
import json
import secrets

from . import bienes as inversiones
from . import inicio
from .aduana import coste_de
from .apuntes import GASTOS, OTRO, claves_de, leer, proveedor, trimestre
from .comprobar import fecha_iso
from .importes import cantidad, solo_codigo_nif
from .trimestre import AÑOS

LIBROS = {
    "gasto_sin_factura": "Apuntar un gasto sin factura en el trimestre",
    "tipo_proveedor": "Poner el tipo de gasto de un proveedor",
    "bien_alta": "Dar de alta un bien de inversión (se amortiza)",
    "peticion_cliente": "Pedir algo al cliente por su portal",
    "memoria": "Escribir un apartado de la memoria de las cuentas anuales",
    "ajuste": "Apuntar un asiento de ajuste en la contabilidad",
    "dato_anio": "Poner un dato del año",
}
# los datos del año que el agente puede proponer (los demás los escribe una persona)
DATOS_PROPONIBLES = {"epigrafe": "Epígrafe del IAE", "inicio": "Día en que empezó el negocio", "capital": "Capital social", "constitucion": "Fecha de constitución",
                     "incn_anterior": "Cifra de negocios del año anterior", "bases_negativas": "Bases negativas pendientes",
                     "plantilla": "Plantilla media del año", "plantilla_antes": "Plantilla media del año anterior",
                     "beneficio_anterior": "Beneficio del año anterior (rebaja del 130)", "pendiente": "IVA a compensar del año anterior",
                     "incremento_fp": "Incremento de fondos propios", "bonificaciones": "Bonificaciones de la cuota",
                     "deducciones": "Deducciones del año", "donativos": "Donativos del año"}


class Invalida(Exception):
    """El texto es para quien propone."""


def _suma(x):
    return hashlib.sha256(
        json.dumps(x, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()[:16]


def _euros(n):
    return f"{n:.2f}".replace(".", ",")


def _escrito(v):
    """Un importe del agente como lo escribiría una persona en la casilla: el número 1.234 (un euro y veintitrés céntimos) es «1,23»,
    no «1.234», que escrito son mil doscientos treinta y cuatro."""
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return _euros(n) if (n := cantidad(v)) else ""
    return str(v or "")


def _año(x):
    try:
        año = int(x)
    except (TypeError, ValueError):
        año = None
    if año not in AÑOS:
        raise Invalida(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    return año


def _presentados(b, año):
    return set(b.cierres.get(año, {}))


# --- validar: (objetivo, datos para guardar y enseñar, avisos) ---


def validar(b, tipo, datos):
    if tipo == "peticion_cliente":
        texto = str(datos.get("texto") or "").strip()
        if not 3 <= len(texto) <= 500:
            raise Invalida("La petición va entre 3 y 500 caracteres, escrita para el cliente.")
        if texto in _abiertas(b):
            raise Invalida("Esa petición ya está abierta en el portal.")
        return f"peticion/{_suma(texto)}", {"texto": texto}, []
    if tipo == "memoria":
        return _validar_memoria(b, datos)
    if tipo == "ajuste":
        return _validar_ajuste(b, datos)
    if tipo == "dato_anio":
        return _validar_dato(b, datos)
    if tipo == "gasto_sin_factura":
        return _validar_gasto(b, datos)
    if tipo == "tipo_proveedor":
        return _validar_tipo(b, datos)
    return _validar_bien(b, datos)


def _memoria(b, año):
    """[[apartado, texto]] de la memoria del año, como en «Contabilidad»: lo que ha escrito una persona y, lo demás, el borrador del programa."""
    from .deposito import borrador_memoria, memoria_de

    hoja, borrador = b.hoja(año), borrador_memoria(b, año)
    if borrador:
        return memoria_de(hoja, borrador)[0]
    if hoja.get("memoria_final"):
        return [list(x) for x in hoja["memoria_final"]]
    raise Invalida("Este cliente no tiene cuentas anuales (no es una sociedad llevada por partida doble).")


def _validar_ajuste(b, d):
    from .partidas import leer_ajustes
    from .pgc import nombre

    año = _año(d.get("año"))
    fila = {"fecha": fecha_iso(d.get("fecha")), "concepto": str(d.get("concepto") or "").strip()[:120],
            "apuntes": [{"cuenta": str(x.get("cuenta", "")).strip(), "debe": _escrito(x.get("debe")), "haber": _escrito(x.get("haber"))}
                        for x in (d.get("apuntes") or [])[:30] if isinstance(x, dict)]}
    bien, mal = leer_ajustes([fila], año)
    if mal or not fila["concepto"]:
        raise Invalida("El asiento tiene que ser de un día del año, con concepto, al menos dos líneas, cuentas de los grupos 1 a 7 e importes positivos, y "
                       "cuadrar (debe = haber).")
    if any(all(x[k] == bien[0][k] for k in ("fecha", "concepto", "apuntes")) for x in leer_ajustes(b.hoja(año).get("ajustes") or [], año)[0]):
        raise Invalida("Ese mismo asiento ya está apuntado en la contabilidad.")
    avisos = []
    sociedad = b.hoja(año).get("datos", {}).get("forma") == "sociedad"
    if any(c[0] in "67" for c, _, _ in bien[0]["apuntes"]) and not sociedad:
        avisos.append("Mueve el resultado de un autónomo: no entra en los libros ni en el 130; si es gasto o ingreso del año, hay que apuntarlo allí.")
    lineas = [{"cuenta": c, "nombre": nombre(c), "debe": dd, "haber": h} for c, dd, h in bien[0]["apuntes"]]
    objetivo = f"ajuste/{año}/{_suma(fila)}"
    if d.get("no_deduce") in (True, "si") and sociedad:  # no es del asiento en sí: el mismo, con la marca o sin ella, no se apunta dos veces
        fila["no_deduce"] = "si"
        avisos.append("No cuenta en el Impuesto sobre Sociedades: su gasto no se deduce (o su ingreso no tributa).")
    return objetivo, {"año": año, "fila": fila, "lineas": lineas}, avisos


def _validar_dato(b, d):
    año = _año(d.get("año"))
    campo, valor = str(d.get("campo") or ""), d.get("valor")
    if isinstance(valor, float) and campo != "epigrafe":  # el número 2.125 (una plantilla media) es «2,125»: escrito con punto serían dos mil
        valor = f"{valor:.4f}".rstrip("0").rstrip(".").replace(".", ",")
    valor = str(valor if valor is not None else "").strip()[:200]
    if campo in ("constitucion", "inicio"):  # como las guarda la pantalla
        valor = fecha_iso(valor) or valor
    if campo not in DATOS_PROPONIBLES:
        raise Invalida("Ese dato no se puede proponer. Se pueden: " + ", ".join(DATOS_PROPONIBLES))
    hoja = b.hoja(año)
    antes = str((hoja.get("datos") or {}).get(campo, ""))
    if antes == valor:
        raise Invalida("Ese dato ya tiene ese valor.")
    *_, errores = leer({**hoja, "datos": {**(hoja.get("datos") or {}), campo: valor}}, año)
    if any(e["lista"] == "datos" and e["campo"] == campo for e in errores):
        raise Invalida(f"«{valor}» no vale para {DATOS_PROPONIBLES[campo].lower()}.")
    avisos = [f"El año {año} tiene trimestres presentados: el cambio puede mover lo ya presentado."] if _presentados(b, año) else []
    return f"dato/{año}/{campo}", {"año": año, "campo": campo, "texto_campo": DATOS_PROPONIBLES[campo], "valor": valor, "antes": antes}, avisos


def _validar_memoria(b, d):
    año = _año(d.get("año"))
    apartado, texto = str(d.get("apartado") or "").strip(), str(d.get("texto") or "").strip()
    memoria = _memoria(b, año)
    titulos = [t for t, _ in memoria]
    if apartado not in titulos:
        raise Invalida("Ese apartado no está en la memoria. Los apartados son: " + "; ".join(titulos))
    if not 10 <= len(texto) <= 20000:
        raise Invalida("El texto del apartado va de 10 a 20.000 caracteres.")
    antes = dict(memoria)[apartado]
    avisos = ["El texto aún tiene huecos entre corchetes: complétalos antes de presentar."] if "[" in texto else []
    if antes == texto:
        raise Invalida("Ese apartado ya dice exactamente eso.")
    return f"memoria/{año}/{titulos.index(apartado)}", {"año": año, "apartado": apartado, "texto": texto, "texto_antes": antes}, avisos


def _validar_gasto(b, d):
    fecha = fecha_iso(d.get("fecha"))
    if not fecha:
        raise Invalida("La fecha del gasto va como 2026-02-15, y tiene que existir.")
    año, t = _año(fecha[:4]), trimestre(fecha)
    if t in _presentados(b, año):
        raise Invalida(f"El {t}T de {año} ya está presentado: no se le añaden gastos.")
    importe = cantidad(d.get("importe", ""))
    if importe is None or importe <= 0:
        raise Invalida("El importe del gasto va en euros y mayor que cero.")
    retencion = cantidad(d.get("retencion") or "0")
    if retencion is None or retencion < 0:
        raise Invalida("La retención va en euros (0 si no hay).")
    fila = {
        "fecha": fecha,
        "concepto": str(d.get("concepto") or ""),
        "nombre": str(d.get("nombre") or "").strip()[:200],
        "importe": _euros(importe),
        "nif": solo_codigo_nif(str(d.get("nif") or "")),
        "retencion": _euros(retencion) if retencion else "",
    }
    if fila["concepto"] not in GASTOS or fila["concepto"] == "INV":
        raise Invalida(
            "Tipo de gasto: "
            + ", ".join(f"{k} ({v})" for k, v in GASTOS.items() if k != "INV")
            + "."
        )
    errores = leer(
        {
            "version": 0,
            "ingresos": {},
            "otros": {str(t): [{c: fila[c] for c in OTRO}]},
            "tratos": {},
            "datos": {},
        },
        año,
    )[4]
    graves = [e["texto"] for e in errores if e["grave"]]
    if graves:
        raise Invalida("; ".join(graves))
    avisos = [e["texto"] for e in errores if not e["grave"]]
    if fila["concepto"] in ("G04", "G10") and not fila["nif"]:
        avisos.append(
            "Un sueldo sin el NIF del trabajador no entra en el 111 ni en el 190."
        )
    if _suma(fila) in _filas(b, año, t):
        raise Invalida("Ese mismo gasto ya está apuntado en el trimestre.")
    datos = {
        "año": año,
        "t": t,
        "fila": fila,
        "texto_concepto": GASTOS[fila["concepto"]],
    }
    return f"{año}/{t}/{_suma(fila)}", datos, avisos


def _filas(b, año, t):
    """Las sumas de los gastos sin factura ya escritos en ese trimestre, para no apuntar dos veces lo mismo."""
    return {
        _suma(
            {
                c: r.get(c, "")
                for c in ("fecha", "concepto", "nombre", "importe", "nif", "retencion")
            }
        )
        for r in b.hoja(año)["otros"].get(str(t), [])
    }


def _validar_tipo(b, d):
    año = _año(d.get("año"))
    nif, concepto = str(d.get("nif") or "").strip(), str(d.get("concepto") or "")
    if not nif.startswith("@"):  # el que no tiene NIF va por su nombre (`apuntes.proveedor`)
        nif = solo_codigo_nif(nif)
    if concepto not in GASTOS:
        raise Invalida(
            "Tipo de gasto: " + ", ".join(f"{k} ({v})" for k, v in GASTOS.items()) + "."
        )
    suyas = [
        f
        for f in b.todas()
        if proveedor(f["datos"]) == nif
        and (f["datos"].get("fecha") or "")[:4] == str(año)
    ]
    if not nif or not suyas:
        raise Invalida(f"No hay facturas de {año} con el NIF {nif or '(vacío)'}.")
    antes = (b.hoja(año)["tratos"].get(nif) or {}).get("concepto", "")
    if antes == concepto:
        raise Invalida("Ese proveedor ya tiene ese tipo de gasto.")
    avisos = []
    if antes:
        avisos.append(
            f"Ya tenía tipo de gasto ({GASTOS.get(antes, antes)}): se cambia."
        )
    if hechos := sorted(_presentados(b, año)):
        avisos.append(
            f"Hay trimestres presentados ({', '.join(f'{t}T' for t in hechos)}): si cambia lo que cuenta en el 130, saldrá como diferencia."
        )
    if concepto == "INV":
        avisos.append(
            "Como bien de inversión, sus facturas dejan de ser gasto del trimestre y se amortizan: hay que darlas de alta en «Año»."
        )
    nombre = next(
        (f["datos"]["emisor"] for f in suyas if f["datos"].get("emisor")), nif
    )
    return (
        f"{año}/{nif}",
        {
            "año": año,
            "nif": nif,
            "nombre": nombre,
            "facturas": len(suyas),
            "concepto": concepto,
            "texto_concepto": GASTOS[concepto],
            "antes": antes,
            "texto_antes": GASTOS.get(antes, ""),
        },
        avisos,
    )


def _valor_de(b, f):
    """Lo que cuesta el bien según su factura: la base más el IVA que no se deduce y el recargo (como `bienes.propuestos`)."""
    from .cuentas import preparar

    fecha = f["datos"].get("fecha") or ""
    if not fecha[:4].isdigit() or int(fecha[:4]) not in AÑOS:
        return None
    lineas = [x for x in preparar(b, int(fecha[:4]), trimestre(fecha))["gastos"] if x.get("id") == f["id"]]
    return round(sum(coste_de(x) + x["cuota"] - x["deducible"] + (x.get("recargo") or 0) for x in lineas), 2) if lineas else None


def _trato(b, f):
    """(año, clave de su propio trato, proveedor, tipo de gasto que tiene puesto: el suyo o el de su proveedor) de una factura."""
    d = f["datos"]
    año, nif = int((d.get("fecha") or "0")[:4]), proveedor(d)
    tratos = b.hoja(año)["tratos"] if año in AÑOS else {}
    claves = [*("|".join(k) for k in claves_de(d)[:-1]), nif]
    return año, claves[0], nif, next((x for k in claves if (x := tratos.get(k))), {}).get("concepto", "")


def _validar_bien(b, d):
    factura, avisos, f = str(d.get("factura") or ""), [], None
    if factura:
        f = next((x for x in b.todas() if x["id"] == factura), None)
        if f is None:
            raise Invalida(f"No hay ninguna factura {factura}.")
        if f["estado"] not in ("sola", "aprobada"):
            raise Invalida("La factura aún no está aprobada: primero hay que revisarla.")
        if factura in {x.get("factura") for x in b.bienes["lista"]}:
            raise Invalida("Esa factura ya está dada de alta como bien.")
    if str(d.get("clase") or "") not in inversiones.CLASES:
        raise Invalida("Clase: " + ", ".join(f"{k} ({v[0]}, hasta {v[1]} %)" for k, v in inversiones.CLASES.items()) + ".")
    valor = d.get("valor", "")
    if f is not None and (de_factura := _valor_de(b, f)) is not None:
        if valor in ("", None):
            valor = de_factura
        elif abs((cantidad(valor) or 0) - de_factura) > .005:
            avisos.append(f"Según la factura, el bien vale {_euros(de_factura)} € (base más el IVA que no se deduce); se propone {_euros(cantidad(valor) or 0)} €.")
    crudo = {"id": "", "nombre": d.get("nombre", ""), "clase": d.get("clase", ""), "fecha": fecha_iso(d.get("fecha")), "valor": valor,
             "porcentaje": d.get("porcentaje", ""), "afecto": d.get("afecto", ""), "escaso": "1" if d.get("escaso") else "", "baja": "", "factura": factura,
             "identificador": d.get("identificador", "")}
    try:
        (fila,) = inversiones.limpiar([crudo])
    except ValueError:
        raise Invalida("Faltan el nombre, el valor y la fecha en que se empieza a usar.") from None
    bien, errores = inversiones.leer([fila])
    if errores or not bien:
        raise Invalida("; ".join(f"{e['campo']}: {e['texto']}" for e in errores) or "El bien no se entiende.")
    fila["valor"] = _euros(bien[0]["valor"])
    if any(_suma({**x, "id": ""}) == _suma(fila) for x in b.bienes["lista"]):
        raise Invalida("Ese bien ya está en la lista.")
    clase, ident = inversiones.CLASES[fila["clase"]], inversiones.IDENTIFICADOR.get(fila["clase"])
    datos = {"fila": fila, "texto_clase": f"{clase[0]} (hasta el {clase[1]} % al año)"}
    if ident and not fila.get("identificador"):
        avisos.append(f"Falta {ident}, que pide el libro de bienes de inversión: escríbela en «Año» al aceptarlo.")
    if f is not None:  # que su factura deje de ser gasto del trimestre: si no, contaría dos veces (gasto y amortización)
        año, clave, nif, concepto = _trato(b, f)
        if año in AÑOS and nif and concepto != "INV":
            datos["marcar"] = {"año": año, "clave": clave, "nif": nif}
            avisos.append("Su factura pasa a ser bien de inversión: deja de contar como gasto del trimestre y se amortiza")
            if (t := trimestre(f["datos"]["fecha"])) in _presentados(b, año):
                avisos.append(f"La factura es del {t}T de {año}, ya presentado: saldrá como diferencia")
    return f"bien/{factura or _suma(fila)}", datos, avisos


# --- huella: lo que debe seguir igual hasta aceptarla ---


def _abiertas(b):
    from .portal import Portal

    return {p["texto"] for p in Portal(b).leer()["peticiones"] if p["estado"] != "cerrada"}


def ahora(b, tipo, objetivo, datos):
    if tipo == "ajuste":
        _, año, suma = objetivo.split("/")
        return [any(_suma({k: x.get(k) for k in ("fecha", "concepto", "apuntes")}) == suma for x in b.hoja(int(año)).get("ajustes") or [])]
    if tipo == "dato_anio":
        _, año, campo = objetivo.split("/")
        return [str((b.hoja(int(año)).get("datos") or {}).get(campo, ""))]
    if tipo == "memoria":
        _, año, n = objetivo.split("/")
        return [_suma(_memoria(b, int(año))[int(n)])]
    if tipo == "peticion_cliente":  # esa, no las demás: al aceptar una caducaban todas las otras
        return [objetivo.split("/")[1] in {_suma(t) for t in _abiertas(b)}]
    if tipo == "gasto_sin_factura":
        año, t, suma = objetivo.split("/")
        año, t = int(año), int(t)
        return [t in _presentados(b, año), suma in _filas(b, año, t)]
    if tipo == "tipo_proveedor":
        año, nif = objetivo.split("/", 1)
        return [(b.hoja(int(año))["tratos"].get(nif) or {}).get("concepto", "")]
    clave = objetivo.split("/", 1)[1]
    # su factura: que siga aprobada, con los mismos datos y dejando de ser gasto (porque ya es de inversión o porque se va a marcar)
    f = next((x for x in b.todas() if x["id"] == clave), None)
    return [
        any(
            x.get("factura") == clave or _suma({**x, "id": ""}) == clave
            for x in b.bienes["lista"]
        ),
        f and [f["estado"] in ("sola", "aprobada"), f["datos"], "marcar" in datos or _trato(b, f)[3] == "INV"],
    ]


# --- aplicar (al aceptar una persona) ---


def aplicar(b, tipo, datos):
    from .cuentas import _turno

    if tipo == "peticion_cliente":
        from .portal import Portal

        try:
            Portal(b).pedir(datos["texto"], "agente (aceptado por una persona)")
        except ValueError as e:
            raise Invalida(str(e)) from None
        return

    with _turno, b.turno():  # como al guardar desde la pantalla: una escritura cada vez y con versión nueva
        if tipo in ("ajuste", "dato_anio"):
            hoja = b.hoja(datos["año"])
            antes = (hoja.get("datos") or {}).get("inicio", "")
            if tipo == "ajuste":
                hoja["ajustes"] = [*(hoja.get("ajustes") or []), {**datos["fila"], "id": secrets.token_hex(4)}]
            else:
                hoja["datos"] = {**(hoja.get("datos") or {}), datos["campo"]: datos["valor"]}
            b.guardar_hoja(datos["año"], hoja | {"version": hoja["version"] + 1})
            inicio.en_todos(b, datos["año"], antes, hoja["datos"].get("inicio", ""))  # como al guardar desde la pantalla
            return
        if tipo == "memoria":
            memoria = _memoria(b, datos["año"])
            for x in memoria:
                if x[0] == datos["apartado"]:
                    x[1] = datos["texto"]
            from .deposito import borrador_memoria, con_su_borrador

            hoja = b.hoja(datos["año"])  # con el borrador de ahora al lado, para avisar si luego cambian las cuentas
            b.guardar_hoja(datos["año"], hoja | con_su_borrador(hoja, memoria, borrador_memoria(b, datos["año"])) | {"version": hoja["version"] + 1})
            return
        if tipo == "bien_alta":
            v = b.bienes
            b.bienes = {"version": v["version"] + 1, "lista": [*v["lista"], {**datos["fila"], "id": secrets.token_hex(4)}]}
            if m := datos.get("marcar"):
                hoja = b.hoja(m["año"])
                hoja["tratos"][m["clave"]] = ({"iva": "", "gasto": "", "base": ""} | (hoja["tratos"].get(m["clave"]) or hoja["tratos"].get(m["nif"]) or {})
                                              | {"concepto": "INV"})
                b.guardar_hoja(m["año"], hoja | {"version": hoja["version"] + 1})
            return
        hoja = b.hoja(datos["año"])
        if tipo == "gasto_sin_factura":
            if datos["t"] in _presentados(b, datos["año"]):
                raise Invalida("Ese trimestre se ha presentado entretanto.")
            hoja["otros"].setdefault(str(datos["t"]), []).append({c: datos["fila"][c] for c in OTRO})
        else:
            hoja["tratos"][datos["nif"]] = {"iva": "", "gasto": "", "base": ""} | (hoja["tratos"].get(datos["nif"]) or {}) | {"concepto": datos["concepto"]}
        b.guardar_hoja(datos["año"], hoja | {"version": hoja["version"] + 1})
