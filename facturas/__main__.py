"""python -m facturas ejemplo|leer|revisar|trimestre <carpeta>"""
import argparse
import locale
import os
import re
import subprocess
import sys
import textwrap
import webbrowser
from . import copias
from pathlib import Path

from .bandeja import FORMATOS, Bandeja, carpeta_privada
from .certificados import par
from .comprobar import fecha_escrita, fecha_iso
from .importes import coma, eur
from .version import AVISO, ORDEN
from . import privado


def _dia(texto):
    """Una fecha escrita en una orden, como en las pantallas (el día primero, o AAAA-MM-DD). Vacía se queda vacía."""
    if texto.strip() and not fecha_iso(texto):
        raise argparse.ArgumentTypeError(f"«{texto}» no es una fecha: escríbela como 10/05/2026")
    return fecha_iso(texto)


def leer(a):
    from . import lectora

    if a.local is None and a.tope is None and not a.sin_modelo:
        sys.exit("Di con qué se leen: --sin-modelo (lo que dice su texto: al momento y sin instalar nada), --local (con un modelo de este ordenador, sin coste) "
                 "o --tope (dólares, con la API de Claude).")
    b = Bandeja(a.carpeta)
    n = _negocio(a, b)
    if not n["nif"]:
        sys.exit("La primera vez hacen falta --nombre y --nif del negocio que recibe las facturas.")
    e, gemelas = b.meter_electronicas(), b.con_gemela()
    if e:
        print(f"Facturas electrónicas nuevas: {e}, sin gastar nada.")
    nuevas, cliente = list(b.nuevas()), f"{n['nombre']} (NIF {n['nif']})"
    lectura, malas, corte, _ = lectora.reglas()
    if nuevas and a.local is not None:
        try:
            lectura, malas, corte, ve = lectora.local(a.local, cliente, n["nif"])
        except ValueError as x:
            sys.exit(str(x))
        if not ve:
            print(f"El modelo {a.local} no ve imágenes: los escaneos se leen solo con el texto del OCR y van todos a revisión.")
    elif nuevas and not a.sin_modelo:
        lectura, malas, corte, _ = lectora.api(a.modelo, cliente, n["nif"])
    gastado, leidas = 0, 0
    try:
        for f, coste, fallo in lectora.tanda(b, nuevas, lectura, malas, corte, None if a.local is not None else a.tope):
            if fallo:
                print(f"{f.name}: {fallo}")
            gastado, leidas = gastado + coste, leidas + 1
    except lectora.Parada as p:
        if not p.tope:
            sys.exit(str(p))
        print(p)
    iguales = [f.name for _, f in b._sin_leer(FORMATOS) if f.stem in gemelas]
    if iguales:
        print(f"Sin leer porque ya está la electrónica con el mismo nombre: {', '.join(iguales)}")
    coste = f"coste {gastado:.3f} $" if a.tope is not None else "sin coste, en este ordenador"
    print(f"Leídas {leidas} facturas nuevas; {coste}. Para verlas: {ORDEN} revisar {a.carpeta}")


def _spfe(e, a):
    """La factura en UBL y la solución pública de facturación electrónica de la AEAT (de momento, su entorno de pruebas)."""
    from . import spfe, ubl
    from .emitir import NoSePuede
    from .verifactu import contexto

    try:
        if a.que == "ubl":
            if not a.numserie:
                sys.exit("Di qué factura: por ejemplo, ubl F2026-00002.")
            salida = a.salida or Path(f"{a.numserie}.xml")
            salida.write_bytes(e.ubl(a.numserie))
            return print(f"Escrita la {a.numserie} en UBL (perfil de la SPFE): {salida}")
        # sin --certificado ni --clave, los de «Datos para emitir» de la carpeta
        certificado, clave = par(a.certificado or e.ajustes["certificado"], a.clave or e.ajustes["clave"])
        if not (certificado and clave):
            sys.exit("Para hablar con la SPFE hace falta --certificado (el .p12 o .pfx del negocio; si va en PEM, también --clave), o "
                     "escribirlos en «Datos para emitir».")
        from getpass import getpass

        ctx = contexto(certificado, clave, lambda: getpass("Contraseña de la clave del certificado: "))
        if a.que == "spfe-enviar":
            dentro = {n for n, x in e.spfe().items() if x["dentro"]}
            numseries = [a.numserie] if a.numserie else [f["numserie"] for f in reversed(e.todas()) if f["tipo"] in ("F1", "R1")
                                                          and not f["anulada"] and f["numserie"] not in dentro and f["fecha"] >= ubl.DESDE
                                                          and (f["destinatario"] or {}).get("pais", "ES") == "ES"][:spfe.MAXIMO]
            if not numseries:
                return print("No queda ninguna factura por mandar a la SPFE.")
            r = e.spfe_enviar(numseries, ctx)
        elif not a.numserie:
            sys.exit("Di qué factura: por ejemplo, F2026-00002.")
        elif a.que == "spfe-validar":
            r = e.spfe_validar(a.numserie, ctx)
        elif a.que == "spfe-anular":
            r = e.spfe_anular(a.numserie, a.motivo, ctx)
        else:
            if not (a.como and a.fecha):
                sys.exit("Con «spfe-estado» hacen falta --como (cobrada, impagada…) y --fecha.")
            r = e.spfe_estado(a.numserie, a.como, a.fecha, ctx)
    except NoSePuede as x:
        sys.exit(str(x))
    except EOFError:
        sys.exit("La contraseña de la clave se pide en un terminal: lánzalo en uno.")
    except (OSError, ValueError) as x:  # el certificado no se abre o la contraseña no vale
        sys.exit(f"No se ha podido abrir el certificado: {type(x).__name__}.")
    if r.get("fallo"):
        sys.exit(r["texto"])
    print(f"Respuesta de la AEAT: {r['codigo']} {r['texto']}".rstrip())
    for x in r["facturas"]:
        print(f"  {x['numserie']}: {'bien' if x['bien'] else 'MAL'}" + "".join(f"\n    {c} {t}" for c, t in zip(x["codigos"], x["textos"]) if not x["bien"]))


def sii(a):
    """El Suministro Inmediato de Información del IVA: ver lo pendiente, sacar los XML o enviarlo."""
    from datetime import date
    from getpass import getpass

    from . import sii as s
    from .emitir import Emision
    from .verifactu import contexto

    b = Bandeja(a.carpeta)
    su, e = s.Suministro(b), Emision(b)
    if not su.desde(a.ejercicio):
        sys.exit(f"En «Datos del año» de {a.ejercicio} no pone desde qué mes se lleva el SII.")
    p = su.pendiente(a.ejercicio)
    hoy = date.today().isoformat()
    if a.que == "ver":
        print(f"SII de {a.ejercicio} desde {su.desde(a.ejercicio)[1]:02d}/{a.ejercicio}, entorno de {e.ajustes['entorno']}.")
        print(f"Al día: {p['al_dia']}. Por mandar: {len(p['A0'])} altas, {len(p['A1'])} modificaciones, {len(p['baja'])} bajas.")
        for r in p["A0"] + p["A1"]:
            tarde = " (fuera de plazo)" if r["plazo"] < hoy else ""
            print(f"  {s.LIBROS[r['libro']]:<19} {fecha_escrita(r['fecha'])}  {s.dicho(r):<20} {r['nombre'][:30]:<30} {eur(r['total']):>14}  plazo {fecha_escrita(r['plazo'])}{tarde}")
        for r in p["baja"]:
            print(f"  baja de {s.LIBROS[r['libro']]:<11} {fecha_escrita(r['fecha'])}  {r['numero']}")
        for r in p["bloqueados"]:
            print(f"  sin poder mandar: {r['numero']} ({r['nombre']}): " + " ".join(r["avisos"]))
        for d in p["sin_numero"]:
            print(f"  sin número de factura: {d}")
        for f in su.filas()[-10:]:
            if f["estado"] not in ("Correcto",):
                print(f"  respuesta {f['cuando'][:16]} {s.dicho(f)}: {f['estado']} {f['codigo']} {f['texto']}".rstrip())
        return
    if a.que == "xml":
        a.salida.mkdir(parents=True, exist_ok=True)
        titular = {"nombre": b.negocio["nombre"], "nif": b.negocio["nif"]}
        for libro in s.LIBROS:  # también los cobros y pagos del criterio de caja y los bienes de inversión
            for accion in ("baja", "A0", "A1"):
                regs = [r for r in p[accion] if r["libro"] == libro]
                if regs:
                    cuerpo = s.baja(libro, titular, regs) if accion == "baja" else s.lote(libro, titular, regs, accion)
                    f = a.salida / f"SII_{a.ejercicio}_{libro}_{accion}.xml"
                    f.write_bytes(s.sobre(cuerpo))
                    print(f"{f}: {len(regs)} registros")
        return
    if not (p["A0"] or p["A1"] or p["baja"]):
        return print("No hay nada que mandar: la AEAT tiene lo mismo que el programa.")
    certificado, clave = par(a.certificado or e.ajustes.get("certificado"), a.clave or e.ajustes.get("clave"))
    if not (certificado and clave):
        sys.exit("Para enviar hace falta --certificado (el .p12 o .pfx del negocio; si va en PEM, también --clave), o escribirlos en «Datos para emitir».")
    try:
        ctx = contexto(certificado, clave, lambda: getpass("Contraseña de la clave del certificado: "))
    except EOFError:
        sys.exit("La contraseña de la clave se pide en un terminal: lánzalo en uno.")
    except (OSError, ValueError) as x:
        sys.exit(f"No se ha podido abrir el certificado: {type(x).__name__}.")
    from .version import Caducada

    try:
        hecho = su.enviar(a.ejercicio, ctx)
    except Caducada as x:
        sys.exit(str(x))
    for h in hecho:
        que = {"A0": "altas", "A1": "modificaciones", "baja": "bajas"}[h["accion"]]
        print(f"{s.LIBROS[h['libro']]}, {que}: {h['enviados']} enviados; {h['estado'] or h['error']}")
        for l in h["lineas"]:
            print(f"  {s.dicho({'libro': h['libro'], **l})}: {l['estado']} {l['codigo']} {l['texto']}" + (f" — {s.EXPLICA[l['codigo']]}" if l["codigo"] in s.EXPLICA else ""))


def recibidas(a):
    """Las facturas que llegan por la SPFE: consultar, descargar, pago y rechazo."""
    from datetime import date, timedelta
    from getpass import getpass

    from .buzon_spfe import Buzon
    from .emitir import Emision, NoSePuede
    from .verifactu import contexto

    b = Bandeja(a.carpeta)
    buzon, e = Buzon(b), Emision(b)
    if a.que == "ver":
        for x in buzon.facturas():
            print(f"{fecha_escrita(x['fecha'])}  {x['nif']:<12} {x['numserie']:<20} {'descargada' if x['fichero'] else 'sin descargar':<14} {x['estado'] or '-'}")
        return print("Ninguna todavía: «consultar» pregunta a la SPFE.") if not buzon.facturas() else None
    certificado, clave = par(a.certificado or e.ajustes["certificado"], a.clave or e.ajustes["clave"])
    if not (certificado and clave):
        sys.exit("Para hablar con la SPFE hace falta --certificado (el .p12 o .pfx del negocio; si va en PEM, también --clave), o escribirlos en «Datos para emitir».")
    # lo que se sabe sin la AEAT, antes de pedir la contraseña
    if a.que == "consultar" and (faltan := buzon.espera()):
        sys.exit(f"La AEAT pide como mucho una consulta por hora: vuelve a intentarlo dentro de {faltan} minutos.")
    if a.que == "descargar" and not any(x["localizador"] and not x["fichero"] for x in buzon.facturas()):
        return print("No queda ninguna por descargar: «consultar» mira si ha llegado alguna.")
    if a.que not in ("consultar", "descargar"):
        if not a.numserie:
            sys.exit("Di qué factura: su número (y --nif del proveedor si hay dos con el mismo número).")
        de = [x for x in buzon.facturas() if x["numserie"] == a.numserie and (not a.nif or x["nif"] == a.nif.upper())
              and (not a.fecha_factura or x["fecha"] == a.fecha_factura)]
        if len(de) != 1:
            sys.exit("No hay ninguna factura de la SPFE con ese número: «consultar» y «descargar» la traen." if not de
                     else "Hay varias con ese número: di --nif del proveedor o --fecha-factura.")
    try:
        ctx = contexto(certificado, clave, lambda: getpass("Contraseña de la clave del certificado: "))
        if a.que == "consultar":
            hasta = a.hasta or date.today().isoformat()
            desde = a.desde or (date.fromisoformat(hasta) - timedelta(days=31)).isoformat()
            r = buzon.consultar(ctx, desde, hasta)
            print(f"La SPFE tiene {r['encontradas']} facturas a tu nombre expedidas del {fecha_escrita(desde)} al {fecha_escrita(hasta)}; nuevas: {r['nuevas']}.")
            if r["nuevas"]:
                print("Para traerlas: recibidas <carpeta> descargar")
        elif a.que == "descargar":
            escritos = buzon.descargar(ctx)
            print(f"Descargadas {len(escritos)}: " + ", ".join(escritos) if escritos else "No queda ninguna por descargar.")
        else:
            que = a.que.replace("-", " ")
            r = buzon.comunicar(de[0]["nif"], de[0]["numserie"], a.fecha_factura or de[0]["fecha"], que, ctx,
                                a.fecha or (date.today().isoformat() if que in ("pagada", "rechazada") else None), a.vencimiento, a.motivo)
            print(f"Respuesta de la AEAT: {r['codigo']} {r['texto']}".rstrip() + ("" if r["bien"] else " — no se ha apuntado"))
    except NoSePuede as x:
        sys.exit(str(x))
    except EOFError:
        sys.exit("La contraseña de la clave se pide en un terminal: lánzalo en uno.")
    except (OSError, ValueError) as x:
        sys.exit(f"No se ha podido abrir el certificado: {type(x).__name__}.")


def _facturae(e, a):
    from .emitir import NoSePuede

    if not a.numserie:
        sys.exit("Di qué factura: por ejemplo, facturae F2026-00002.")
    salida = a.salida or Path(f"{a.numserie}.{'xml' if a.sin_firmar else 'xsig'}")
    dir3 = dict(zip(("oficina", "organo", "unidad"), a.dir3)) if a.dir3 else None
    try:
        if a.sin_firmar:
            xml = e.facturae(a.numserie, dir3, firmar=False)
        else:
            from getpass import getpass

            xml = e.facturae(a.numserie, dir3, getpass("Contraseña de la clave del certificado (vacía si no tiene): "),
                             certificado=a.certificado, clave=a.clave)
    except NoSePuede as x:
        sys.exit(str(x))
    except EOFError:
        sys.exit("La contraseña de la clave se pide en un terminal: lánzalo en uno, o sácala sin firmar (--sin-firmar).")
    salida.write_bytes(xml)
    print(f"Escrita la {a.numserie} en Facturae 3.2.2{' sin firmar' if a.sin_firmar else ', firmada'}: {salida}")


def _negocio(a, b):
    if a.nombre or a.nif:
        from .emitir import Emision, NoSePuede

        try:
            Emision(b).poner_negocio(a.nombre or None, a.nif or None)
        except NoSePuede as e:
            sys.exit(str(e))
    return b.negocio


def _quien_abre(a):
    """(persona, solo_ver, apuntar) para la pantalla (`Despacho.quien_abre`): quien diga --usuario o, si no, el usuario del sistema."""
    import getpass

    from .despacho import Despacho

    try:
        return Despacho(a.despacho).quien_abre(a.carpeta, a.usuario or getpass.getuser())
    except ValueError as e:
        sys.exit(f"{e} Con --usuario <clave> (mira «despacho usuarios»).")


def revisar(a):
    from .despacho import Despacho
    from .pantalla import servidor
    from .recuperar import Estropeada, mal

    if rotos := mal(a.carpeta):
        raise Estropeada(rotos)
    b = Bandeja(a.carpeta)
    _negocio(a, b)
    if n := b.meter_electronicas():
        print(f"Facturas electrónicas nuevas: {n}")
    persona, solo_ver, apuntar = _quien_abre(a)
    b.repasar()  # por si han cambiado las reglas desde la última vez
    if persona:
        print(f"Abierta como {persona}{' (solo consulta)' if solo_ver else ''}.")
    despacho = getattr(a, "despacho", None)
    sigue = Despacho(despacho).vigilar(b.carpeta, persona)
    _servir(a, lambda puerto: servidor(b, puerto, persona=persona, solo_ver=solo_ver, apuntar=apuntar, despacho=despacho, sigue=sigue),
            ("carpeta", b.carpeta.resolve(), persona, solo_ver, despacho), "resumen", "Pantalla de revisión en {} (Ctrl+C para cerrarla)")


def _servir(a, hacer, que, pagina, dicho):
    """Abre en el navegador lo que sirve `hacer(puerto)`, y lo deja servido. Si `que` ya estaba abierto en ese puerto, se enseña esa ventana."""
    from . import abierto

    s, puerto = abierto.abrir(hacer, a.puerto, abierto.huella(*que))
    url = f"http://127.0.0.1:{puerto}/{pagina}"
    print(dicho.format(url) if s else f"Ya estaba abierto: {url}", flush=True)
    if not a.no_abrir:
        webbrowser.open(url)
    try:
        if s:
            s.serve_forever()
    except KeyboardInterrupt:
        pass


def trimestre(a):
    from .atribucion import del_trimestre, llamarlo
    from .cuentas import _el_390, antes_de_marcar, con_fichero_390, ficheros, presentar, presentar_aparte
    from .inicio import nada_que_presentar
    from .no_periodica import HECHOS
    from .pagos_130 import POR_QUE

    m = re.fullmatch(r"([1-4])T(20\d\d)", a.periodo.upper())
    if not m:
        sys.exit("El trimestre se escribe así: 3T2026")
    t, año = int(m[1]), int(m[2])
    b = Bandeja(a.carpeta)
    if not b.negocio["nif"]:
        sys.exit("Antes hay que leer las facturas de esa carpeta.")
    b.repasar()
    try:
        p, hechos = ficheros(b, año, t)
    except ValueError as e:
        sys.exit(f"Parado: {e}")
    if nada := nada_que_presentar(año, t, p):
        sys.exit(nada)
    (iva, irpf), datos = p["modelos"][-1], p["datos"]
    if p["130s"]:  # comunidad de bienes: el de cada uno
        de_irpf = [(f"130 de {llamarlo(x)}", m["19"]) for x, m in del_trimestre(p, t)]
    else:
        de_irpf = [] if datos["sociedad"] or irpf.no_toca else [("131" if p["actividad_modulos"] else "130", irpf["19"])]
    salen = [*([] if datos["sin_303"] else [("Pago a cuenta del IVA (lo cobra Hacienda, no se presenta)" if "pago" in iva else "303", iva["71"])]), *((f"309 de {HECHOS[m.hecho][1]}", m["24"]) for m in p["m309"]), *de_irpf, *((n[:3], m[max(m)]) for n, m, _ in p["retenciones"])]
    print("   ".join(f"{n}: {eur(v)}" for n, v in salen) + f"   cosas que mirar antes de presentar: {sum(g == 'antes' for g, _ in p['avisos'])}", *hechos, sep="\n")
    if t == 4 and con_fichero_390(datos):
        print(f"390, el resumen del IVA del año: {eur(_el_390(p, año)['86'])} en todo el año. Con él no se paga nada, vence el mismo día y se marca aparte.")
    if irpf.no_toca:
        print("130:", POR_QUE[irpf.no_toca])
    for x in p["problemas_aeat"]:
        print("Ficheros para la sede:", x)
    print(AVISO)
    if a.presentado:
        if t in p["hecho"]:
            if a.con_390 and (antes_de_marcar(b, año, t) or {}).get("falta_390"):  # al marcarlo quedó el 390 por marcar
                presentar_aparte(b, año, ["390"])
                return print("Marcado también el 390.")
            sys.exit("Ese trimestre ya estaba marcado como presentado.")
        antes = antes_de_marcar(b, año, t) or {"antes": [], "falta_390": False, "textos": []}
        if antes["antes"] and not a.con_los_de_antes:
            dice = " ".join(x for x in antes["textos"] if not x.startswith("El 390"))
            sys.exit(f"Sin marcar: {dice} Si están presentados, repite la orden con --con-los-de-antes.")
        presentar(b, año, t, a.con_390)
        print("Marcado como presentado: lo que llegue tarde irá al trimestre siguiente, y si algo cambia se avisará.")
        if antes["falta_390"] and not a.con_390:
            print("El 390 queda por marcar: con --con-390 se marca a la vez y, si no, en «Trimestre» o en «Inicio».")


def corregir(a):
    """Lo que ya se presentó y ahora sale distinto (`rectificar`; con solo el año, lo que se presenta una vez al año: `sustitutivas`): sin decir cuál,
    lo que hay; con una declaración, su fichero para la sede (o el escrito, si se pide que la rectifiquen) o, si ya está hecho, la marca."""
    from . import rectificar
    from .cuentas import preparar

    if re.fullmatch(r"20\d\d", a.periodo):
        return _corregir_año(a, int(a.periodo))
    m = re.fullmatch(r"([1-4])T(20\d\d)", a.periodo.upper())
    if not m:
        sys.exit("El trimestre se escribe así: 2T2026 (y el año, para el 390, el 190, el 180, el 184, el 347 y la renta: 2026)")
    t, ejercicio = int(m[1]), int(m[2])
    b = Bandeja(a.carpeta)
    v = rectificar.ver(b, ejercicio, t, preparar(b, ejercicio, t))

    def elegir(lista, que_es):
        suyas = {x["que"]: x for x in reversed(lista) if a.declaracion in (x["que"], x["que"].partition(":")[0])}  # «130» vale por «130:<quién>», si solo hay uno
        if not suyas:
            sys.exit(f"No hay {que_es} del {a.declaracion} en el {t}T de {ejercicio}.")
        if len(suyas) > 1:
            sys.exit(f"Di cuál: {', '.join(reversed(suyas))}.")
        return next(iter(suyas.values()))

    def copia():
        copias.hacer(b, f"antes de {'quitar' if a.deshacer else 'apuntar'} la corrección del {a.declaracion} del {t}T de {ejercicio}")

    def sale(c):
        dicho = " y ".join(f"{eur(c[k])} a {que}" for k, que in (("pagar", "pagar"), ("devolver", "devolver"), ("compensar", "compensar")) if c[k]) or "nada que pagar"
        r = c.get("recargo")
        return dicho + (f"; por el retraso, un recargo del {r['pct']} % ({eur(r['importe'])}; {eur(r['reducido'])} si se paga en su plazo)"
                        f"{' más intereses' if r['intereses'] else ''}: es una estimación" if r else "")

    if not a.declaracion:
        for x in v["por"]:
            print(f"{x['que']}: el {x['dicho']}. " + (x["dice"] if x.get("dice") else f"No se presentó; ahora, {eur(x['es'])}." if x["clase"] == "nueva" else f"Se presentó: {eur(x['era'])}. Ahora: {eur(x['es'])}."))
            print("   ", x["que_hacer"] if not x["espera"] else f"Corrige antes el {x['espera']}: cambia lo que llega a este.")
            for c in x["cambia"]:
                print(f"      {c['casilla']} {c['texto']}: {eur(c['era'])} → {eur(c['es'])}")
            if not x["espera"] and x["clase"] != "sola":
                for k, c in x["casos"].items():
                    print("    Sale" + {"si": ", si ya llegó la devolución", "no": ", si la devolución no ha llegado"}.get(k, "") + ":", sale(c))
            for n in x["notas"]:
                print("    Ojo:", n)
        for x in v["hechas"]:
            print(f"Corregido el {fecha_escrita(x['dia'])}: {x['dicho']}, {x['como']}.")
        if v["otros"]:
            print("También hay algo por corregir en " + ", ".join(f"el {q}T" for q in v["otros"]) + ".")
        if not v["por"]:
            print(f"Nada que corregir en el {t}T de {ejercicio}: lo presentado sale igual con lo que hay ahora." if t in (b.cierres.get(ejercicio) or {}) or v["hechas"]
                  else f"El {t}T de {ejercicio} no está marcado como presentado.")
        return print(AVISO)
    respuestas = {"justificante": a.justificante, "devuelta": {"si": True, "no": False}.get(a.devuelta), "iban": a.iban, "domiciliada": a.domiciliada}
    try:
        if a.deshacer:
            x = elegir(v["hechas"], "ninguna corrección")
            rectificar.deshacer(b, ejercicio, t, x["que"], copia)
            return print(f"Deshecho: del {x['dicho']} vuelve a valer lo que se presentó antes.")
        x = elegir(v["por"], "nada que corregir")
        if a.presentada or a.igual:
            r = rectificar.presentada(b, ejercicio, t, x["que"], respuestas, igual=a.igual, copia=copia)
            return print(f"Apuntado: del {x['dicho']}, lo presentado es ahora lo de esta carpeta" + ("." if a.igual else f" ({sale(r)})."))
        if x["clase"] == "solicitud":
            texto = x["escrito"]
            for hueco, dato in (("[13 cifras]", a.justificante), ("[IBAN]", a.iban or x["cuenta"])):
                texto = texto.replace(hueco, dato or hueco)
            return print(texto, x["que_hacer"], sep="\n\n")
        if x["clase"] == "sola":
            return print(x["que_hacer"])
        f, r = rectificar.fichero(b, ejercicio, t, x["que"], respuestas)
    except rectificar.NoSePuede as e:
        sys.exit(str(e))
    print(f, f"Sale: {sale(r)}.", "Impórtalo en la sede y comprueba que sale lo mismo. Cuando esté presentado, repite la orden con --presentada.", AVISO, sep="\n")


def _corregir_año(a, ejercicio):
    """`corregir` con el 390, el 190, el 180, el 184, el 347 y la renta (100) de un año."""
    from . import sustitutivas
    from .cuentas import anual
    from .trimestre import AÑOS

    if ejercicio not in AÑOS:
        sys.exit(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    b, modelo = Bandeja(a.carpeta), a.declaracion
    lista = sustitutivas.ver(anual(b, ejercicio)["sustituir"], ejercicio)
    if not modelo:
        for x in lista:
            print(x["dicho"].capitalize() + (f", presentad{'a' if x['modelo'] == '100' else 'o'} el {fecha_escrita(x['dia'])}" if x["dia"] else "") + ": " + (
                "entonces no se guardó lo que decía, y no se puede comparar" if x["sin_foto"] else f"ahora {x['cambian']}" if x["filas"] else "igual que ahora") + ".")
            for f in x["filas"]:
                quien = ", ".join(y for y in ((f["que"], f["quien"]) if x["modelo"] in ("390", "100") else (f["quien"], f["que"])) if y)
                print(f"      {quien}" + {"añadir": " (falta)", "quitar": " (sobra)"}.get(f["hacer"], "") + ": "
                      + "; ".join((f"{c['que']}, " if c["que"] else "") + " → ".join(coma(n) if "%" in c["que"] else eur(n) for n in (c["era"], c["es"])) for c in f["cambios"]))
            if x["filas"] and x["espera"]:
                print(f"    Corrige antes el {x['espera']}: tiene que sumar lo mismo.")
            for y in x["hechos"]:
                print(f"    Cambiado el {fecha_escrita(y['dia'])}: {y['como']}.")
        if not lista:
            print(f"De lo del año {ejercicio} no consta nada como presentado.")
        elif any(x["filas"] for x in lista):
            print("Para cambiarlo: la misma orden, con el modelo detrás del año.")
        return print(AVISO)
    if modelo not in sustitutivas.MODELOS:
        sys.exit(f"Del año se corrigen aquí el {', el '.join(sustitutivas.MODELOS)}.")

    def copia():
        copias.hacer(b, f"antes de {'quitar' if a.deshacer else 'apuntar'} el cambio del {modelo} de {ejercicio}")

    try:
        if a.deshacer:
            sustitutivas.deshacer(b, ejercicio, modelo, copia)
            return print(f"Deshecho: del {modelo} de {ejercicio} vuelve a valer lo que se presentó antes.")
        if a.presentada or a.igual:
            sustitutivas.presentada(b, ejercicio, modelo, a.via, a.justificante, igual=a.igual, copia=copia)
            return print(f"Apuntado: del {modelo} de {ejercicio}, lo presentado es ahora lo de esta carpeta.")
        x = next((x for x in lista if x["modelo"] == modelo), None)
        via = "nadie" if x and x["nadie"] else a.via or ("" if modelo == "390" else "fichero" if a.justificante else "")
        if x and (via in ("formulario", "nadie") or modelo == "100"):  # se cambia allí, sin fichero
            return print(*(f"{i}. {y}" for i, y in enumerate(x["pasos"][modelo if modelo == "100" else via], 1)), "Cuando esté hecho, repite la orden con --presentada.", sep="\n")
        if x and modelo != "390" and not via:
            sys.exit("Di cómo se presentó: --via formulario (se cambia allí mismo) o --via fichero (hace falta otro fichero).")
        f, mal = sustitutivas.fichero(b, ejercicio, modelo, a.justificante)
    except sustitutivas.NoSePuede as e:
        sys.exit(str(e))
    print(f, *(f"Ojo: {y}" for y in mal), *(f"{i}. {y}" for i, y in enumerate(x["pasos"]["390" if modelo == "390" else "fichero"], 1)),
          "Cuando esté presentado, repite la orden con --presentada.", AVISO, sep="\n")


def validar(a):
    """Los ficheros del trimestre (o, con solo el año, el 390), comprobados con el servicio de validación de la AEAT (entorno de pruebas;
    no presenta nada)."""
    from . import ficheros_aeat as F
    from .no_periodica import HECHOS

    m = re.fullmatch(r"(?:([1-4])T)?(20\d\d)", a.periodo.upper())
    if not m:
        sys.exit("El trimestre se escribe así: 3T2026 (y el año, para el 390: 2026)")
    t, ejercicio = int(m[1] or 0), int(m[2])
    b = Bandeja(a.carpeta)
    opciones = {"domiciliar": bool(a.domiciliar), "devolver": bool(a.devolver), "iban": a.domiciliar or a.devolver or ""}
    if t:
        hechos, problemas = F.escribir(b, ejercicio, t, opciones)
    else:  # el resumen anual: el periodo es «0A»
        f, problemas = F.escribir_anual(b, ejercicio, opciones)
        hechos = [("390:0A", f)] if f else []
    for x in problemas:
        print("Ojo:", x)
    for clave, f in hechos:
        modelo, periodo, quien = F.partes_clave(clave, t)
        if a.modelo and modelo != a.modelo:
            continue
        de_que = HECHOS[quien][1] if quien in HECHOS else quien or (periodo if periodo != f"{t}T" else "")
        modelo_txt = f"{modelo} de {de_que}" if de_que else modelo
        try:
            bien, pdf, mensajes = F.validar(f.read_bytes().decode("iso-8859-15"), modelo, ejercicio, periodo)
        except OSError as e:
            print(f"{modelo_txt}: la AEAT no responde ({e}). Su servicio de pruebas abre los días laborables de 8 a 15 h.")
            continue
        if bien:
            borrador = f.with_name(f"{f.stem} borrador AEAT.pdf")
            privado.escribir(borrador, pdf)
            print(f"{modelo_txt}: la AEAT lo da por bueno. Borrador (no vale para presentar): {borrador}")
        else:
            print(f"{modelo_txt}: la AEAT dice que tiene errores:")
        for x in mensajes:
            print("  ", x)


def año(a):
    from .cuentas import fichero_informativa, ficheros_anual, por_el_sii, sin_390

    b = Bandeja(a.carpeta)
    if not b.negocio["nif"]:
        sys.exit("Antes hay que leer las facturas de esa carpeta.")
    b.repasar()
    try:
        x, f = ficheros_anual(b, a.ejercicio)
    except ValueError as e:
        sys.exit(f"Parado: {e}")
    m, n = x["390"], len(x["347"])
    print(("" if sin_390(x["preparado"]["datos"]) else f"390: resultado del año {eur(m['86'])}, volumen {eur(m['108'])}   ")
          + f"347: {n} {'declarado' if n == 1 else 'declarados'}   avisos: {len(x['avisos'])}", f,
          *(y for y in (x["libro_fondos"], x["fichero_390"]) if y), sep="\n")
    for aviso in x["problemas_aeat"]:
        print("Ficheros para la sede:", aviso)
    hay = {f["modelo"] for f in x["190"]} | ({"347"} if x["347"] and not por_el_sii(x["preparado"]["datos"]) else set())  # con el SII no hay 347
    hay |= {"184"} if x["preparado"]["datos"]["atribucion"] else set()  # comunidad de bienes
    for modelo in sorted(hay):
        f, mal = fichero_informativa(b, a.ejercicio, modelo)
        print(f or f"Fichero del {modelo}, sin hacer: " + " ".join(mal))
    print(AVISO)


def renta(a):
    """El apartado de la actividad del 100 y una estimación de la cuota, en pantalla (los datos personales se escriben en «Año»)."""
    from . import renta as r_
    from .trimestre import AÑOS

    if a.ejercicio not in AÑOS:
        sys.exit(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    try:
        v = r_.vista(r_.calcular(Bandeja(a.carpeta), a.ejercicio))
    except ValueError as e:
        sys.exit(f"Parado: {e}")
    for titulo, filas in (("Actividad", v["actividad"]), ("Cuota (estimación)", v["cuota"])):
        if filas:
            print(titulo)
            for c in filas:
                print(f"  {c['casilla'] if c['casilla'].isdigit() else '':>5} {c['texto'][:70]:<70} {eur(c['importe']):>14}")
    for x in v["faltan"]:
        print(f"Falta {x} (en «Año» > «Renta»).")
    for x in [e["texto"] for e in v["errores"]] + v["avisos"]:
        print("·", x)
    print(AVISO)


def contabilidad(a):
    from .partidas import NoSeLleva, balance, llevar, pyg
    from .partidas_excel import excel
    from .trimestre import AÑOS

    if a.ejercicio not in AÑOS:
        sys.exit(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    b = Bandeja(a.carpeta)
    try:
        r = llevar(b, a.ejercicio)
    except NoSeLleva as e:
        sys.exit(str(e))
    salida = b.carpeta / "trimestres"
    carpeta_privada(salida)
    f = excel(salida / f"Contabilidad {a.ejercicio}.xlsx", r)
    bal, (_, resultado) = balance(r["asientos"]), pyg(r["asientos"])
    malas = [c["que"] for c in r["comprobaciones"] if not c["cuadra"]]
    print(f"{len(r['asientos'])} asientos · resultado {eur(resultado)} · balance {eur(bal['total_activo'])} = {eur(bal['total_pasivo'])} · "
          f"{'todo cuadra con los modelos' if not malas else 'NO cuadra: ' + '; '.join(malas)} · avisos: {len(r['avisos'])}", f, AVISO, sep="\n")


def cuentas_anuales(a):
    from .cuentas_anuales import excel, preparar
    from .partidas import NoSeLleva
    from .trimestre import AÑOS

    if a.ejercicio not in AÑOS:
        sys.exit(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    try:
        ca = preparar(Bandeja(a.carpeta), a.ejercicio)
    except NoSeLleva as e:
        sys.exit(str(e))
    salida = a.carpeta / "trimestres"
    carpeta_privada(salida)
    f = excel(salida / f"Cuentas anuales {a.ejercicio}.xlsx", ca)
    c = ca["actual"]
    print(f"Total activo {eur(c['10000'])} = patrimonio neto y pasivo {eur(c['30000'])} · resultado {eur(c['49500'])} · "
          f"{'cuadra' if not ca['errores'] else 'NO cuadra: ' + '; '.join(ca['errores'])} · avisos: {len(ca['avisos'])}", f, AVISO, sep="\n")


def deposito(a):
    from .deposito import Incompleto, Pendiente, preparar
    from .partidas import NoSeLleva

    salida = a.carpeta / "trimestres"
    carpeta_privada(salida)
    try:
        r = preparar(Bandeja(a.carpeta), a.ejercicio, salida, con_pendientes=a.con_pendientes)
    except Pendiente as e:
        for x in e.cosas:
            print("Falta por mirar:", x["texto"])
        sys.exit("No se ha preparado nada: eso puede cambiar las cuentas. Si ya lo has mirado, repite la orden con --con-pendientes.")
    except (Incompleto, NoSeLleva) as e:
        sys.exit(str(e))
    print(f"Depósito: {r['zip']}\nHuella (SHA-256, Base64): {r['huella']}\nCertificación para firmar: {r['certificacion']}\n"
          "Antes de presentarlo, valídalo con scripts/validar_deposito.py (ver su ayuda).")


def _certificado_para_emitir(e, a):
    """En producción cada registro sale a la AEAT en el momento (art. 16.1 del Reglamento), como en la pantalla «Emitir»: antes de emitir
    desde un terminal se abre el certificado del negocio (pide su contraseña) y, emitido, se envía. Da (certificado, clave, contexto), o
    None en pruebas, donde lo emitido puede quedar para enviar después."""
    if e.ajustes["entorno"] != "produccion":
        return None
    certificado, clave = par(*(getattr(a, k, None) or e.ajustes.get(k) for k in ("certificado", "clave")))
    if not (certificado and clave):
        con = "--certificado, o el" if hasattr(a, "certificado") else "el"
        sys.exit(f"En producción cada factura sale a la AEAT en el momento: hace falta el certificado del negocio ({con} de «Datos para "
                 "emitir» de su carpeta). También se puede emitir en la pantalla «Emitir», con el certificado desbloqueado. No se ha emitido nada.")
    from getpass import getpass

    from .verifactu import contexto

    try:
        return certificado, clave, contexto(certificado, clave, lambda: getpass("Contraseña de la clave del certificado: "))
    except EOFError:  # sin un terminal no hay dónde escribir la contraseña
        sys.exit("No se ha emitido nada: la contraseña de la clave se pide en un terminal. Lánzalo en uno, o emite en la pantalla «Emitir» "
                 "con el certificado desbloqueado.")
    except (OSError, ValueError) as x:  # el certificado no se abre o la contraseña no vale
        sys.exit(f"No se ha emitido nada: no se ha podido abrir el certificado ({type(x).__name__}).")


def _enviar_lo_emitido(e, certificado, clave, ctx):
    """Envía lo pendiente con el certificado ya abierto y dice lo que respondió la AEAT."""
    from .emitir import NoSePuede

    try:
        r = e.enviar(certificado, clave, ctx=ctx)
    except NoSePuede as x:  # la AEAT pide esperar entre envíos, o la cadena no cuadra
        sys.exit(f"Emitido, pero sin enviar: {x} Queda para enviar con «emitidas <carpeta> enviar».")
    except (OSError, ValueError) as x:  # no hay red
        sys.exit(f"Emitido, pero no se ha podido enviar ({x}): queda para enviar con «emitidas <carpeta> enviar».")
    _decir_envio(r)


def _decir_envio(r):
    from .verifactu import EXPLICA

    if "error" in r:
        sys.exit(f"La AEAT no lo ha aceptado: {r['error']}")
    if not r["estado"] and not r["lineas"]:
        return print("Ya no queda nada por enviar: lo ha enviado mientras tanto la pantalla u otra orden.")
    print(f"Respuesta de la AEAT: {r['estado']}. Hay que esperar {r['espera']} s antes del siguiente envío.")
    for l in r["lineas"]:
        if l.get("repetido"):
            print(f"  {l['numserie']}: la AEAT ya lo tenía ({l['duplicado']['estado']}) de un envío del que no llegó la respuesta; queda "
                  "apuntado así.")
        if l["estado"] != "Correcto":
            print(f"  {l['numserie']}: {l['estado']} {l['codigo']} {l['texto']}")
            if l["codigo"] in EXPLICA:
                print(f"    Quiere decir que {EXPLICA[l['codigo']]}")


def _presupuestos(e, a):
    """Los presupuestos, y las facturas que se repiten que tocan (con --todas, las emite: es una persona quien lo pide)."""
    from .emitir import NoSePuede
    from .presupuestos import ESTADOS, Presupuestos

    pr = Presupuestos(e.b)
    if a.que == "presupuestos":
        for x in pr.todos():
            total = f"{eur(x['total']):>14}" if x["total"] is not None else " " * 14
            print(f"{x['numero']}  {fecha_escrita(x['fecha'])}  {x['cliente'][:30]:<30} {total}  {ESTADOS[x['estado']]}"
                  + (f" ({x['factura']})" if x["factura"] else " (caducado)" if x["caducado"] else ""))
        return print("Ninguno: se hacen en la pantalla «Emitir».") if not pr.todos() else None
    toca = pr.por_emitir()
    for x in toca:
        total = eur(x["total"]) if x["total"] is not None else ""
        print(f"{x['nombre'][:40]:<40} {x['texto']:<24} {total:>14}  {x['falta'] or ' '.join(x['raro'])}".rstrip())
    if not toca:
        return print("No toca emitir ninguna factura que se repite.")
    if not a.todas:
        return print("Para emitirlas: emitidas <carpeta> repetir --todas")
    abierto = _certificado_para_emitir(e, a)  # en producción, antes de emitir nada
    habia = len(e.todas())
    try:
        for i, k, r in pr.emitir_recurrentes([(x["id"], x["periodo"]) for x in toca if not x["falta"]]):
            print(f"{k}: {r}")
    except NoSePuede as x:
        sys.exit(str(x))
    if len(e.todas()) == habia:
        return print("No se ha emitido ninguna.")
    if abierto:
        return _enviar_lo_emitido(e, *abierto)
    print("Sus registros VERI*FACTU quedan para enviar: emitidas <carpeta> enviar.")


def _cobros(b, a):
    """Las facturas completas que quedan por cobrar. Con «cobrada», antes, una persona dice que se cobró una (en efectivo, en otra cuenta)."""
    from datetime import date

    from . import cobros
    from .emitir import NoSePuede

    if a.que == "cobrada":
        try:
            cobros.apuntar(b, a.numserie or "", a.fecha or date.today().isoformat(), a.importe, a.medio)
        except NoSePuede as x:
            sys.exit(str(x))
        print(f"Apuntado el cobro de la {a.numserie}.")
    deben = [x for x in cobros.ver(b) if x["falta"] > 0]
    for x in deben:
        cuando = f"venció hace {x['dias']} días" if x["dias"] else f"vence el {fecha_escrita(x['vence'])}" if x["vence"] else "sin vencimiento"
        print(f"{x['id']}  {fecha_escrita(x['fecha'])}  {x['nombre'][:34]:<34} {eur(x['falta']):>14}  {cuando}")
    if not deben:
        return print("No queda ninguna factura completa por cobrar.")
    print(f"Por cobrar: {eur(sum(x['falta'] for x in deben))}; vencido: {eur(sum(x['falta'] for x in deben if x['dias']))}.")


def emitidas(a):
    from .emitir import Emision, NoSePuede

    e = Emision(Bandeja(a.carpeta))
    if a.que == "facturae":
        return _facturae(e, a)
    if a.que in ("cobros", "cobrada"):
        return _cobros(e.b, a)
    if a.que in ("presupuestos", "repetir"):
        return _presupuestos(e, a)
    if a.que == "ticketbai":  # los ficheros de alta de Gipuzkoa, firmados y encadenados (para probarlos)
        from getpass import getpass

        from . import ticketbai as tb

        cert_, clave_ = par(a.certificado or e.ajustes.get("certificado"), a.clave or e.ajustes.get("clave"))
        if not (cert_ and clave_ and a.licencia):
            sys.exit("Hacen falta --licencia (la LicenciaTBAI que da la Hacienda Foral) y el certificado (--certificado, o el de "
                     "«Datos para emitir»).")
        try:
            hechos = tb.ficheros(e, a.salida or Path("ticketbai"), cert_, clave_, a.licencia,
                                 contraseña=getpass("Contraseña de la clave del certificado (vacía si no tiene): ") or None)
        except NoSePuede as x:
            sys.exit(str(x))
        for n, f, ident, qr in hechos:
            print(f"{n}: {f}  {ident}\n  {qr}")
        return
    if a.que == "ubl" or a.que.startswith("spfe-"):
        return _spfe(e, a)
    mal = e.comprobar_cadena()
    for m in mal:
        print("MAL:", m)
    pendientes = e.pendientes()
    print(f"Facturas emitidas: {len(e.todas())}. Registros sin enviar a la AEAT: {len(pendientes)}. Entorno: {e.ajustes['entorno']}.")
    if a.que == "corregir":
        a.certificado, a.clave = par(a.certificado, a.clave)
        if e.ajustes["entorno"] == "produccion" and not (a.certificado and a.clave):
            sys.exit("En producción el registro corregido sale a la AEAT en el momento: añade --certificado (y --clave, si va en PEM).")
        try:
            f = e.corregir(a.numserie, {"nombre": a.nombre, "nif": a.nif, "pais": a.pais, "direccion": a.direccion})
        except NoSePuede as x:
            sys.exit(str(x))
        print(f"Corregida la {f['numserie']}: cliente {f['destinatario']['nombre']} ({f['destinatario']['nif']}).")
        if not (a.certificado and a.clave):
            print("Su nuevo registro queda para enviar.")
            return
        a.que, pendientes = "enviar", e.pendientes()
    from .verifactu import desfase

    d = desfase(e.ajustes["entorno"])
    if d is not None and abs(d) > 60:
        print(f"OJO: la hora de este ordenador va {abs(d)} s {'adelantada' if d > 0 else 'atrasada'} respecto a la de Hacienda: ponla en hora.")
    for f in e.todas():
        if f["envio"] == "Incorrecto":
            print(f"  {f['numserie']}: la AEAT rechazó su registro; no se reenvía igual. Corrígela con «corregir».")
    if a.que != "enviar":
        return
    # sin --certificado ni --clave, los de «Datos para emitir» de la carpeta (como con la SPFE)
    a.certificado, a.clave = par(a.certificado or e.ajustes.get("certificado"), a.clave or e.ajustes.get("clave"))
    if not (a.certificado and a.clave):
        sys.exit("Para enviar hace falta --certificado (el .p12 o .pfx del negocio; si va en PEM, también --clave), o escribirlos en "
                 "«Datos para emitir».")
    if a.que == "enviar" and pendientes:
        try:
            from getpass import getpass

            from .verifactu import contexto

            # el certificado se abre antes: lo pendiente se lee después de escribir la contraseña, y no sale otra vez lo que la pantalla
            # haya enviado mientras tanto
            ctx = contexto(a.certificado, a.clave, lambda: getpass("Contraseña de la clave del certificado: "))
            r = e.enviar(a.certificado, a.clave, ctx=ctx)
        except NoSePuede as x:
            sys.exit(str(x))
        except EOFError:  # sin un terminal no hay dónde escribir la contraseña
            sys.exit("No se ha enviado nada: la contraseña de la clave se pide en un terminal. Lánzalo en uno, o desbloquea el "
                     "certificado en la pantalla «Emitir».")
        except (OSError, ValueError) as x:  # el certificado no se abre, la contraseña no vale o no hay red
            sys.exit(f"No se ha podido enviar: {x}")
        _decir_envio(r)


def ingresos(a):
    from .hoja_propia import Notas
    from .importar import NoSeEntiende, importar, leer_gastos

    lista, notas, distintas = "otros" if a.hacer is gastos else "ingresos", Notas(), []
    try:
        if lista == "otros" and (amortizacion := leer_gastos(a.libro)[3]):
            print(f"No se meten {amortizacion} líneas que calcula el programa (la amortización, con los bienes de «Año», y los ajustes de la prorrata).")
        b = Bandeja(a.carpeta)
        copias.hacer(b, f"antes de meter {'gastos' if lista == 'otros' else 'ingresos'} de {a.libro.name}")
        hechos, saltados, _ = importar(b, a.libro, a.sustituir, lista, notas, distintas)
    except NoSeEntiende as e:
        sys.exit(f"{a.libro}: {e}")
    for (año, t), n in hechos.items():
        print(f"{t}T {año}: {n} {'ingresos' if lista == 'ingresos' else 'gastos sin factura'}")
    for (año, t), por in saltados.items():
        print(f"{t}T {año}: no se ha tocado porque {por}")
    if distintas:
        print("Ya estaban, y en el libro dicen otra cosa (con --sustituir se pone lo del libro):", "; ".join(distintas))
    for texto in (*(x for x, _ in notas.no_entran(a.libro.name)), *(x for _, x in notas.dichas(a.libro.name))):
        print(texto)


def gastos(a):
    ingresos(a)


def tipos(a):
    from .apuntes import GASTOS
    from .importar import NoSeEntiende, poner_tipos

    try:
        b = Bandeja(a.carpeta)
        copias.hacer(b, f"antes de poner los tipos de gasto de {a.libro.name}")
        puestos, fuera = poner_tipos(b, a.ejercicio, a.libro)
    except NoSeEntiende as e:
        sys.exit(f"{a.libro}: {e}")
    for nif, nombre, tipo in puestos:
        print(f"{nombre} ({nif}): {GASTOS[tipo]}")
    print(f"Puesto el tipo de gasto de {len(puestos)} proveedores. Los que ya lo tenían no se han tocado."
          + (f" Del libro, sin facturas en la carpeta: {len(fuera)}." if fuera else ""))


def presentados(a):
    from .apuntes import SIN_303
    from .pasos import seguidos
    from .presentados import NoSeEntiende, de_fichero, marcar

    try:
        b = Bandeja(a.carpeta)
        leidos = [de_fichero(f) for f in a.justificantes]
        copias.hacer(b, "antes de dar trimestres por presentados")
        hechos = marcar(b, leidos)
    except NoSeEntiende as e:
        sys.exit(str(e))
    for año, t, modelos in hechos:
        if not modelos:
            print(f"{t}T {año}: presentado, como los que van después (sin su justificante: vale lo que calcule el programa)")
            continue
        d = b.hoja(año)["datos"]
        suyos = ["303"] * (d.get("regimen_iva") not in SIN_303) + ["131" if d.get("metodo_irpf") == "modulos" else "130"] * (d.get("forma") != "sociedad")
        faltan = [m for m in suyos if m not in modelos]
        print(f"{t}T {año}: presentado ({seguidos(modelos)} del justificante" + (f"; del {' y el '.join(faltan)}, lo que calcule el programa" if faltan else "") + ")")


def venir(a):
    from .cuentas import Viejo
    from .venir import MAXIMO, Venida, como_es

    v = Venida(Bandeja(a.carpeta))
    for f in a.ficheros:
        try:
            if f.stat().st_size > MAXIMO:
                sys.exit(f"{f}: es demasiado grande para ser un libro o un justificante")
            v.dejar(f.name, f.read_bytes())
        except (OSError, ValueError) as e:
            sys.exit(f"{f}: {e}")
        for x in [x for x in v.ficheros if x["pregunta"] and a.de]:
            v.decir(x["id"], a.de)
    r = v.ver(a.sustituir)
    for x in r["ficheros"]:
        print(f"{x['nombre']}: {x['texto'] or x['mal']}")
    for x in r["trimestres"]:
        dicho = [f"{x[c]['n']} {que} ({eur(x[c]['importe'])}" + (f", IVA {eur(x[c]['iva'])}" if c != "otros" else "") + (f", retenido {eur(x[c]['retenido'])}" if x[c]["retenido"] else "") + ")"
                 + (f", que no se traen: {x[c]['no']}" if x[c]["no"] else f", de las que ya están {x[c]['estaban']}" if x[c]["estaban"] else "")
                 + (f"; dicen otra cosa: {'; '.join(x[c]['distintas'])}" if x[c]["distintas"] else "")
                 for c, que in (("ingresos", "ventas"), ("compras", "compras"), ("otros", "gastos sin factura")) if x[c]]
        dicho += [f"{m['modelo']} presentado, {eur(m['importe'])}" for m in x["modelos"]] + [x["cuadre"]] * bool(x["cuadre"])
        print(f"{x['t']}T {x['año']}: {'; '.join(dicho)}")
    if como := r["como"]:
        print(f"En «Datos del año» de {' y '.join(map(str, como['años']))} no hay nada escrito. Se pondrá: {como_es(como)}. {como['por']}".rstrip(),
              "Si no es así, escríbelo allí antes: de ello depende lo que se hace con el IVA de las compras.")
    for x in r["avisos"]:
        print("Aviso:", x["texto"])
    if r["error"]:
        sys.exit(r["error"])
    if not r["puede"]:
        sys.exit("No hay nada que traer.")
    if a.mirar:
        print("No se ha traído nada. Para traerlo, lo mismo sin --mirar.")
        return
    try:
        hecho = v.traer(a.sustituir)
    except Viejo:
        sys.exit("Los datos han cambiado en la pantalla mientras se traían. No se ha traído nada: vuelve a lanzarlo.")
    print("Hecho, con una copia antes:")
    for x in hecho["contado"]:
        print(" ", x)
    if hecho["queda"]:
        print("Lo que queda por hacer:")
    for x in hecho["queda"]:
        print("  -", x["texto"])


def cierre(a):
    from .cierre import lista
    from .trimestre import AÑOS

    if a.ejercicio not in AÑOS:
        sys.exit(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    puntos = lista(Bandeja(a.carpeta), a.ejercicio)
    for x in puntos:
        marca = {"bien": "✓", "falta": "✗", "saber": "→", "no_aplica": "·"}[x["estado"]]
        print(f"{marca} {x['que']}" + (f": {x['detalle']}" if x["detalle"] else ""))
    print(f"Faltan {sum(x['estado'] == 'falta' for x in puntos)} cosas para cerrar {a.ejercicio}.")


def decidir(a):
    from .para_decidir import ver

    r = ver(Bandeja(a.carpeta))
    grave = {"antes": "Antes de presentar", "revisa": "Revisa", "ojo": "Para saber"}
    for c in r["cosas"]:
        importe = f" · {eur(c['importe'])}" if c["importe"] else ""
        print(f"[{c.get('rotulo') or grave[c['gravedad']]}] {r['tipos'][c['tipo']]}: {c['titulo']}{importe}")
        for m in c["motivos"]:
            print(f"    {m}")
        if c["propone"]:
            print(f"    Propone {c['propone']['quien']}: {c['propone']['texto']}")
    print(f"{len(r['cosas'])} cosas para decidir ({r['graves']} {'urgente' if r['graves'] == 1 else 'urgentes'}). Se deciden en la pantalla «Para decidir».")


def incluidas(a):
    from .presentados import NoSeEntiende, incluidas as hacer

    b = Bandeja(a.carpeta)
    try:
        copias.hacer(b, f"antes de decidir con {a.libro.name} qué entró en lo presentado")
        resumen, sin = hacer(b, a.libro, a.ejercicio)
    except NoSeEntiende as e:
        sys.exit(str(e))
    for t, r in resumen.items():
        print(f"{t}T {a.ejercicio}: {r['ahora']} facturas presentadas (antes se daban {r['antes']}); entran {len(r['entran'])}"
              + (f"; {len(r['abiertas'])} no se presentaron e irán al primer trimestre abierto" if r["abiertas"] else "")
              + (f"; {len(r['de_otros'])} salen de un trimestre de otro año, donde se daban por presentadas por su fecha" if r["de_otros"] else "")
              + (f"; {len(r['ya_presentadas'])} ya estaban en otro trimestre presentado con este programa y se quedan en él (míralas)" if r["ya_presentadas"] else "")
              + (f"; {r['sin_casar']} no están en el libro y se quedan aquí por su fecha (míralas)" if r["sin_casar"] else ""))
    if sin:
        print(f"En el libro y no en la carpeta ({len(sin)}): faltan esas facturas o se apuntaron distinto.")
        for x in sin:
            print(f"   {x['registro']}  {x['nif']}  {x['numero']}  {eur(x['total'])}")


def juntar(a):
    from .juntar import NoSePuede, juntar as hacer

    try:
        r = hacer(a.carpeta, a.de)
    except NoSePuede as e:
        sys.exit(str(e))
    print(f"Hecho en {a.carpeta}: {r['facturas']} facturas ({r['repetidas']} estaban en más de una carpeta), {r['movimientos']} movimientos del banco"
          + (f" y {r['sin_leer']} {'documentos' if r['sin_leer'] > 1 else 'documento'} sin leer." if r["sin_leer"] else "."))
    for x in r["renombradas"]:
        print("  Renombrada:", x)
    for x in r["avisos"]:
        print("  Ojo:", x)


def declaracion(a):
    """Solo para quien fabrica el programa: sus datos, la declaración responsable de esta versión y su PDF."""
    from .declaracion import TITULO, NoSePuede, apartados, pdf, poner_productor, productor, suscribir, suscrita

    if any(v is not None for v in (a.nombre, a.nif, a.direccion)):
        antes = suscrita()
        poner_productor(a.nombre, a.nif, a.direccion)
        if antes and not suscrita():
            print("Has cambiado tus datos: la declaración queda sin suscribir hasta que la vuelvas a suscribir.")
    if a.suscribir:
        print(TITULO, "", *(f"{n}) {t}: {x}" for n, t, x in apartados()), "", sep="\n")
        if not sys.stdin.isatty():
            sys.exit("La declaración la suscribe en persona quien fabrica el programa: hazlo desde un terminal.")
        if input("¿Eres quien fabrica este programa y suscribes esta declaración responsable para esta versión? Escribe «suscribo»: ").strip().lower() != "suscribo":
            sys.exit("No se ha suscrito.")
        try:
            suscribir(a.suscribir)
        except NoSePuede as x:
            sys.exit(str(x))
    p, firma = productor(), suscrita()
    print(f"Productor: {p['nombre'] or '(falta)'}, NIF {p['nif'] or '(falta)'}, {p['direccion'] or '(falta la dirección)'}")
    print(f"Declaración de esta versión: {'suscrita el ' + fecha_escrita(firma['fecha']) + ' en ' + firma['lugar'] if firma else 'SIN SUSCRIBIR'}")
    if a.pdf:
        a.pdf.write_bytes(pdf())
        print(f"PDF en {a.pdf}")


def ejemplo(a):
    from . import demo
    from .ejemplo import crear

    a.carpeta.mkdir(parents=True, exist_ok=True)
    if any(a.carpeta.iterdir()):
        sys.exit("Esa carpeta no está vacía; elige otra para el ejemplo.")
    demo.crear(a.negocio, a.carpeta) if a.negocio else crear(a.carpeta)
    print(f"Hecho, con facturas inventadas y sin gastar nada. Para verlas: {ORDEN} revisar {a.carpeta}")


def despacho(a):
    from .despacho import Despacho

    d = Despacho(a.despacho)
    try:
        if a.que == "alta":
            if not (a.clave and a.carpeta):
                sys.exit(f"Uso: {ORDEN} despacho alta <clave> <carpeta>")
            d.alta(a.clave, a.carpeta)
            d.apuntar("persona", "alta", a.clave)
            print(f"Cliente «{a.clave}» dado de alta.")
        elif a.que == "baja":
            if not a.clave:
                sys.exit(f"Uso: {ORDEN} despacho baja <clave>")
            if a.clave in {c["clave"] for c in d.clientes()} and (queda := d.honorarios("lo_que_queda").get(a.clave)):
                _seguro(a, queda, f"¿Quitas a «{a.clave}» de la lista igual?")
            d.baja(a.clave)
            d.apuntar("persona", "baja", a.clave)
            print(f"Cliente «{a.clave}» quitado de la lista; su carpeta sigue igual.")
        elif a.que == "ver":
            for c in d.clientes():
                print(
                    f"{c['clave']:<20} {c['nombre'] or '(sin nombre)':<35} {c['carpeta']}"
                    f"{'  ← sus datos están estropeados' if c['roto'] else '' if c['existe'] else '  ← sin datos del programa'}"
                )
        elif a.que == "tablero":
            from .revision import urgencia

            for c in sorted(d.tablero(), key=urgencia):  # lo más urgente arriba
                if "error" in c:
                    print(f"{c['clave']}: {c['error']}")
                    continue
                p = c["proximo"]
                plazo = (
                    f"{fecha_escrita(p['fecha'])} {'/'.join(p['modelos'])}{' (presentado)' if p.get('presentado') else ''}"
                    if p
                    else "sin plazos cerca"
                )
                pend = (
                    "; ".join(x.get("dicho") or f"{x['n']} {x['texto']}" for x in c["pendiente"])  # sin «dicho»: una fila guardada de antes
                    or "nada pendiente"
                )
                espera = f" · {c['esperando']} pedido al cliente sin contestar" if c.get("esperando") else ""
                if h := c.get("honorarios"):
                    espera += f" · honorarios sin cobrar: {h['n']} ({eur(h['importe'])}{', ' + str(h['vencidas']) + ' de más de 30 días' if h['vencidas'] else ''})"
                print(f"{c['clave']}: {plazo} · {pend}{espera}")
                for x in c.get("alertas", []):
                    if x["gravedad"] != "para_saber":
                        print(f"   {'URGENTE' if x['gravedad'] == 'urgente' else 'revisa'}: {x['texto']}")
            if x := d.honorarios("de_antiguos"):
                print(f"De quienes ya no son clientes: honorarios sin cobrar: {x['n']} ({eur(x['importe'])})")
        elif a.que == "usuarios":
            from .despacho import ROLES

            for k, u in d.usuarios().items():
                print(f"{k:<15} {u['nombre']:<25} {ROLES[u['rol']].split(':')[0]:<9} {', '.join(u['clientes']) or ('todos' if u['rol'] == 'titular' else 'ninguno')}")
        elif a.que == "usuario-alta":
            if not (a.clave and a.rol):
                sys.exit(f"Uso: {ORDEN} despacho usuario-alta <clave> --rol titular|contable|consulta [--nombre N] [--clientes a,b]")
            d.alta_usuario(a.clave, a.nombre, a.rol, [c.strip() for c in a.clientes.split(",") if c.strip()])
            d.apuntar("persona", "usuario-alta", detalle={"usuario": a.clave, "rol": a.rol})
            print(f"Usuario «{a.clave}» dado de alta.")
        elif a.que == "usuario-baja":
            if not a.clave:
                sys.exit(f"Uso: {ORDEN} despacho usuario-baja <clave>")
            d.baja_usuario(a.clave)
            d.apuntar("persona", "usuario-baja", detalle={"usuario": a.clave})
            print(f"Usuario «{a.clave}» dado de baja.")
        elif a.que == "marca":
            if any(x is not None for x in (a.nombre, a.color, a.logo)) or a.quitar:
                for aviso in d.poner_marca(a.nombre, a.color, a.logo, a.quitar):
                    print(aviso)
                d.apuntar("persona", "marca")
            m = d.marca()
            print(f"Nombre: {m['nombre'] or '(sin poner)'}\nColor: {m['color'] or '(el del programa)'}\nLogo: {'sí' if m['logo'] else 'no'}")
        elif a.que == "honorarios":
            _honorarios(d, a)
        elif a.que == "recuperar":
            dia = d.recuperar()
            d.apuntar("persona", "recuperar", detalle={"lista": dia})
            print(f"Puesta la lista del despacho como quedó el {fecha_escrita(dia)}.")
        else:
            if d.registro.exists():
                print(d.registro.read_text(), end="")
    except (ValueError, KeyError) as e:
        sys.exit(f"No se puede: {e}")


def _seguro(a, dicho, pregunta):
    """Antes de algo que se lleva por delante lo que conviene mirar: se dice qué, y se contesta en el terminal (o con --seguro, ya se ha dicho que sí)."""
    print(dicho)
    if not a.seguro and not (sys.stdin.isatty() and input(f"{pregunta} (sí/no): ").strip().lower() in ("sí", "si", "s")):
        sys.exit("No se ha cambiado nada." + ("" if sys.stdin.isatty() else " Para hacerlo igual, repite la orden con --seguro."))


def _poner_honorarios(h, a):
    """La cuota de un cliente. Lo que no se dice en la orden se queda como estaba (con «», se quita); y si cambia el importe hay que decir desde qué mes."""
    dicho = {"importe": a.importe, "periodo": a.periodo, "desde": a.desde, "iva": a.iva, "retencion": a.retencion, "direccion": a.direccion, "concepto": a.concepto,
             "baja": a.baja_desde, "iban": a.iban, "mandato": a.mandato, "mandato_fecha": a.mandato_fecha}
    escrito = {k: str(v) for k, v in h.escrito(a.cliente).items() if k != "antes"} | {k: v for k, v in dicho.items() if v is not None}
    desde = a.importe_desde or ""
    if (p := h.pregunta(a.cliente, escrito, importe_desde=desde)) and p.get("opciones"):
        meses = ", ".join(f"{o['valor'][5:]}/{o['valor'][:4]}" for o in p["opciones"][:12])
        defecto = f"{p['defecto'][5:]}/{p['defecto'][:4]}"
        if not sys.stdin.isatty():
            sys.exit(f"{p['texto']} Dilo con --importe-desde, por ejemplo {defecto} (puede ser {meses}…). No se ha guardado nada.")
        desde = input(f"{p['texto']} Mes ({meses}…) [{defecto}]: ").strip() or defecto
        p = h.pregunta(a.cliente, escrito, importe_desde=desde)
    if p:
        _seguro(a, p["texto"], f"¿{p['boton']}?")
    h.poner(a.cliente, escrito, importe_desde=desde)
    print(f"Honorarios de «{a.cliente}» guardados." if escrito.get("importe") else f"Honorarios de «{a.cliente}» quitados.")


def _honorarios(d, a):
    """`despacho honorarios ver|propia <carpeta>|poner|emitir|cobrar|acreedor|remesa|anular|abonar|devolver`."""
    from .honorarios import Honorarios

    h, accion = Honorarios(d), a.clave or "ver"
    if accion == "propia":
        if not a.carpeta:
            sys.exit(f"Uso: {ORDEN} despacho honorarios propia <carpeta del despacho>")
        h.poner_propia(a.carpeta)
        print("Las facturas de honorarios se emitirán desde", a.carpeta)
    elif accion == "poner":
        if not a.cliente:
            sys.exit(f"Uso: {ORDEN} despacho honorarios poner --cliente <clave> --importe 150 --desde 01/2026 [--periodo …]")
        _poner_honorarios(h, a)
    elif accion == "emitir":
        cuales = [(x["clave"], x["periodo"]) for x in h.por_facturar() if not a.cliente or x["clave"] == a.cliente]
        if not cuales:
            return print("No hay nada por facturar.")
        from .emitir import Emision

        propia = h.propia()
        e = Emision(propia) if propia is not None else None
        abierto = _certificado_para_emitir(e, a) if e else None  # en producción, antes de emitir nada (sin carpeta, lo dice `emitir`)
        habia = len(e.todas()) if e else 0
        for clave, periodo, r in h.emitir(cuales):
            print(f"{clave} {periodo}: {r}")
        if abierto and len(e.todas()) > habia:
            _enviar_lo_emitido(e, *abierto)
    elif accion == "acreedor":
        h.poner_acreedor(a.iban or "", a.bic or "", a.sufijo or "000")
        print("Guardada la cuenta del despacho para las remesas.")
    elif accion == "remesa":
        if not a.fecha:
            sys.exit(f"Uso: {ORDEN} despacho honorarios remesa --fecha 05/02/2026 (el día del cargo)")
        if pagadas := [x["numserie"] for x in h.por_remesar() if x.get("propuesta")]:
            _seguro(a, f"En el extracto del banco hay una entrada que parece el cobro de la {' o la '.join(pagadas)}: si lo es, con el recibo se le cobra dos veces. Míralo en «Honorarios».",
                    "¿Preparas la remesa igual?")
        r = h.remesar(a.fecha)
        print(f"Remesa {r['id']}: {r['n']} {'recibo' if r['n'] == 1 else 'recibos'}, {eur(r['importe'])}. Súbela a la banca electrónica: {r['fichero']}")
    elif accion == "anular":
        if not a.remesa:
            sys.exit(f"Uso: {ORDEN} despacho honorarios anular --remesa REM-… (una que no se haya mandado al banco)")
        h.anular(a.remesa)
        print(f"Remesa {a.remesa} anulada: sus facturas vuelven a estar por remesar. No subas su fichero al banco.")
    elif accion == "abonar":
        if not a.remesa:
            sys.exit(f"Uso: {ORDEN} despacho honorarios abonar --remesa REM-… --fecha 06/02/2026 (sin --fecha, se quita el abono)")
        h.abonar(a.remesa, a.fecha or "")
        print(f"Remesa {a.remesa} abonada el {fecha_escrita(a.fecha)}: sus facturas, cobradas." if a.fecha else
              f"Remesa {a.remesa} sin abonar: sus facturas vuelven a estar por cobrar.")
    elif accion == "devolver":
        if not a.factura:
            sys.exit(f"Uso: {ORDEN} despacho honorarios devolver --factura F2026-00003 (con --quitar, no lo ha devuelto: se marcó por error)")
        (h.no_devuelto if a.quitar else h.devolver)(a.factura)
        print(f"{a.factura}: vuelve a contar en su remesa." if a.quitar else f"{a.factura}: recibo devuelto, vuelve a estar sin cobrar.")
    elif accion == "cobrar":
        if not a.factura:
            sys.exit(f"Uso: {ORDEN} despacho honorarios cobrar --factura F2026-00003 --fecha 05/02/2026 (sin --fecha: no cobrada)")
        h.cobrar(a.factura, a.fecha or "")
        print(f"{a.factura}: {'cobrada el ' + fecha_escrita(a.fecha) if a.fecha else 'sin cobrar'}.")
    else:
        v = h.ver()
        print("Carpeta del despacho:", v["propia"] or "(sin poner: `despacho honorarios propia <carpeta>`)")
        for x in v["por_facturar"]:
            print(f"Por facturar: {x['clave']} {x['texto']}: {eur(x['a_pagar'])}" + (f" (falta {' y '.join(x['falta'])})" if x["falta"] else ""))
        for x in v["emitidas"]:
            print(f"{x['numserie']} {x['clave']} {x['texto']}: {eur(x['a_pagar'])} · "
                  + (f"cobrada el {fecha_escrita(x['cobrada'])}{' según el banco' if x.get('de_banco') else ''}" if x["cobrada"] else f"sin cobrar ({x['dias']} días)"
                     + (f"; quedan {eur(x['queda'])}" if x["queda"] != x["a_pagar"] else "") + (f"; en el extracto, el {fecha_escrita(x['propuesta']['fecha'])}" if x.get("propuesta") else "")))


def portal(a):
    from .despacho import Despacho
    from .portal import Portal

    d = Despacho(a.despacho)
    if a.que == "servir":
        from .portal_servidor import servidor

        try:
            s = servidor(d, a.puerto, a.host)
        except OSError as e:  # el puerto lo elige quien lo pone detrás de HTTPS: no se cambia por otro
            sys.exit(f"No se puede abrir el portal en {a.host}:{a.puerto} ({e.strerror}). Si ya estaba abierto, no hace falta abrirlo otra vez; si ese puerto lo tiene otro "
                     "programa, elige uno con --puerto.")
        if a.host not in ("127.0.0.1", "localhost", "::1"):
            print("Atención: el portal escucha fuera de este ordenador. Para Internet, ponlo detrás de HTTPS (un proxy con certificado).")
        print(f"Portal de clientes en http://{a.host}:{s.server_port}/p/<enlace> (Ctrl+C para cerrarlo)", flush=True)
        try:
            s.serve_forever()
        except KeyboardInterrupt:
            pass
        return
    if not a.clave:
        sys.exit(f"Uso: {ORDEN} portal enlace|anular <clave del cliente> [--base https://…]")
    try:
        b = d.bandeja(a.clave)
    except (KeyError, ValueError):
        sys.exit(f"No hay ningún cliente «{a.clave}» en el despacho.")
    if a.que == "anular":
        Portal(b).anular()
        d.apuntar("persona", "portal_anular", a.clave)
        print("Enlace anulado.")
    else:
        try:
            url = Portal(b).enlace_nuevo(a.base)
        except ValueError as e:
            sys.exit(str(e))
        d.apuntar("persona", "portal_enlace", a.clave)
        print(f"Enlace del portal (solo se enseña ahora; el anterior queda anulado):\n{url}")


def mcp(a):
    from .despacho import Despacho
    from .mcp import Servidor

    d = Despacho(a.despacho)
    if d.usuarios() and a.usuario not in d.usuarios():
        sys.exit("Este despacho tiene usuarios: arranca el servidor con --usuario <clave> (mira «despacho usuarios»).")
    Servidor(d, a.usuario if d.usuarios() else None).correr()


def exportar(a):
    from .enlace import exportar as hacer
    from .partidas import NoSeLleva
    from .trimestre import AÑOS

    if a.ejercicio not in AÑOS:
        sys.exit(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    try:
        f, asientos, apuntes = hacer(Bandeja(a.carpeta), a.ejercicio, a.formato, a.digitos)
    except (NoSeLleva, ValueError) as e:
        sys.exit(str(e))
    print(f"{asientos} asientos, {apuntes} apuntes (sin la regularización ni el cierre), subcuentas de {a.digitos} cifras", f, sep="\n")


def saldos(a):
    from .contable import NoVale, guardar_apertura, version
    from .enlace import NoSeEntiende, leer_balance
    from .trimestre import AÑOS

    if a.ejercicio not in AÑOS:
        sys.exit(f"El año va de {min(AÑOS)} a {max(AÑOS)}.")
    b = Bandeja(a.carpeta)
    try:
        filas, gastos, avisos = leer_balance(a.balance.name, a.balance.read_bytes())
    except NoSeEntiende as e:
        sys.exit(f"No se entiende el balance: {e}")
    for x in avisos:
        print("Aviso:", x)
    if any(x.startswith("Los saldos no cuadran") for x in avisos):
        sys.exit("No se guarda: la apertura tiene que cuadrar.")
    hoja = b.hoja(a.ejercicio)
    if hoja.get("apertura") and not a.sustituir:
        sys.exit(f"{a.ejercicio} ya tiene una apertura escrita ({len(hoja['apertura'])} líneas). Con --sustituir se cambia.")
    copias.hacer(b, f"antes de meter la apertura de {a.balance.name}")
    try:
        guardar_apertura(b, a.ejercicio, {"version": version(hoja, "apertura"), "filas": filas, "anterior": gastos})
    except NoVale as e:  # lo mismo que en la pantalla: con algo que no vale no se guarda
        sys.exit(f"No se guarda: {e}")
    print(f"Apertura de {a.ejercicio}: {len(filas)} cuentas" + (f" y {len(gastos)} de gastos e ingresos de {a.ejercicio - 1}" if gastos else "") + ". Revísala en «Contabilidad» > «Apertura».")


def main():
    from .leer import MODELO as MODELO_LOCAL
    from .version import NOMBRE, VERSION

    p = argparse.ArgumentParser(prog="facturas")
    p.add_argument("--version", action="version", version=f"{NOMBRE} {VERSION}")
    s = p.add_subparsers(required=True)
    for f, ayuda in ((leer, "lee las facturas nuevas de la carpeta: sin instalar nada (--sin-modelo), con un modelo de este ordenador (--local) o con la API de Claude (cuesta dinero)"),
                     (revisar, "abre la pantalla de revisión"), (ejemplo, "crea una carpeta con facturas inventadas"),
                     (trimestre, "prepara los libros y los borradores del 303 y el 130"),
                     (año, "prepara los borradores del 390 y el 347 de un año"),
                     (renta, "la actividad en la renta (modelo 100) y una estimación de la cuota; los datos personales, en la pantalla «Año»"),
                     (emitidas, "comprueba las facturas emitidas y envía sus registros VERI*FACTU a la AEAT"),
                     (recibidas, "las facturas que te llegan por la solución pública de facturación electrónica (SPFE): consultar, descargar, pago y rechazo"),
                     (sii, "Suministro Inmediato de Información del IVA: lo pendiente de mandar, sus XML o enviarlo a la AEAT"),
                     (ingresos, "mete los ingresos de un libro registro de facturas expedidas en Excel (el de Tugesto o el de Hacienda)"),
                     (gastos, "mete los gastos sin factura (nóminas, cuotas de autónomo…) de un libro registro de gastos en Excel"),
                     (tipos, "pone el tipo de gasto de cada proveedor que aún no lo tiene, como lo llevaba un libro de gastos (Tugesto o Hacienda)"),
                     (presentados, "da por presentados los trimestres hechos con otro programa, con sus justificantes de Hacienda: el PDF o el .txt de cada declaración"),
                     (venir, "trae de otro programa lo que llevaba: sus libros de IVA y de IRPF (Excel) y los justificantes de lo presentado (el PDF o el .txt de la sede), todo de una vez"),
                     (contabilidad, "contabilidad por partida doble del año (diario, mayor, balance y pérdidas y ganancias) en Excel"),
                     (cuentas_anuales, "cuentas anuales de una sociedad en el modelo de pymes del Registro Mercantil (Excel)"),
                     (deposito, "depósito digital de las cuentas anuales en el Registro Mercantil: ZIP con XBRL y XML, y la certificación"),
                     (cierre, "lo que hay que tener hecho para cerrar un año, punto por punto"),
                     (decidir, "lo que espera a una persona en este cliente, de lo más grave a lo menos (lo mismo que la pantalla «Para decidir»)"),
                     (incluidas, "con el libro de facturas recibidas del programa con el que se presentaron los trimestres, qué facturas entraron de verdad en cada uno"),
                     (juntar, "junta varias carpetas (por ejemplo, una por trimestre) en una nueva; las de origen no se tocan"),
                     (corregir, "lo que ya se presentó y ahora sale distinto: qué cambia y cómo se corrige (303 rectificativa, complementarias o solicitud)"),
                     (validar, "comprueba los ficheros del 303, 130, 111 y 115 de un trimestre, o el 390 del año, con el servicio de validación de la AEAT (no presenta)"),
                     (exportar, "el diario del año para otro programa de contabilidad (Sage 50, o Excel para a3 y otros)"),
                     (saldos, "la apertura del año desde un balance de sumas y saldos de otro programa (Excel o CSV)"),
                     (entregar, "todos los datos de un cliente en un ZIP, para dárselos (queda apuntado)"),
                     (recuperar, "vuelve a poner los datos de una carpeta que no se abre porque están estropeados, con su última copia buena"),
                     (borrar, "borra la carpeta de un cliente: pasado el plazo de conservación o entregado y sin cambios (pide confirmarlo)")):
        x = s.add_parser(f.__name__, help=ayuda)
        x.set_defaults(hacer=f)
        x.add_argument("carpeta", type=Path)
        if f is leer:
            g = x.add_mutually_exclusive_group()
            g.add_argument("--tope", type=float, help="con la API de Claude: dólares; puede pasarse en lo que cueste una factura")
            g.add_argument("--sin-modelo", action="store_true", help="con lo que dice el texto de cada una: al momento, sin coste y sin instalar nada; lo que no esté claro queda en blanco")
            g.add_argument("--local", nargs="?", const=MODELO_LOCAL, metavar="MODELO",
                           help=f"con un modelo de Ollama de este ordenador: nada sale de él y no cuesta (por defecto, {MODELO_LOCAL})")
            x.add_argument("--modelo", default="claude-haiku-5-5", help="de la API de Claude")
        if f is ejemplo:
            from .demo import NEGOCIOS
            x.add_argument("--negocio", choices=sorted(NEGOCIOS), help="un negocio entero con lo de todo el año hasta hoy, en lugar de unas pocas facturas: "
                           + "; ".join(f"{k}, {titulo[0].lower()}{titulo[1:]}" for k, (_, _, titulo, _) in NEGOCIOS.items()))
        if f in (leer, revisar):
            x.add_argument("--nombre", help="del negocio que recibe las facturas"), x.add_argument("--nif")
        if f is recuperar:
            x.add_argument("--mirar", action="store_true", help="solo dice qué está mal y de qué copia saldría")
            x.add_argument("--usuario", help="si la carpeta es de un despacho con usuarios: quién la recupera")
            x.add_argument("--despacho", type=Path, help="fichero del despacho (por defecto ~/.config/facturas/despacho.json)")
        if f is validar:
            x.add_argument("periodo", help="por ejemplo, 3T2026; solo el año (2026), el 390")
            x.add_argument("--modelo", choices=("303", "309", "130", "131", "111", "115", "390"), help="solo ese")
            g = x.add_mutually_exclusive_group()
            g.add_argument("--domiciliar", metavar="IBAN", help="el pago se domicilia en esa cuenta")
            g.add_argument("--devolver", metavar="IBAN", help="en el último 303 del año (o cada mes en el registro de devolución mensual): "
                           "devolución de todo el saldo a esa cuenta; en el 390, que se pidió. Lo mismo que escribir la cuenta en «Datos del año»")
        if f is trimestre:
            x.add_argument("periodo", help="por ejemplo, 3T2026")
            x.add_argument("--presentado", action="store_true", help="márcalo cuando ya esté presentado en Hacienda")
            x.add_argument("--con-los-de-antes", action="store_true", help="con «--presentado»: marca también los trimestres de antes que no lo estén")
            x.add_argument("--con-390", action="store_true", help="con «--presentado», en el 4.º: el resumen del IVA del año también está presentado")
        if f is corregir:
            x.add_argument("periodo", help="por ejemplo, 2T2026; con solo el año (2026), el 390, el 190, el 180, el 184, el 347 y la renta (100)")
            x.add_argument("declaracion", nargs="?", help="la que se corrige, como sale en la lista: 303, 130, 111…; sin ella, la lista de lo que hay que corregir")
            x.add_argument("--justificante", default="", help="el número de justificante de lo que se presentó (13 cifras)")
            x.add_argument("--via", choices=("formulario", "fichero"), default="", help="en el 190, el 180, el 184 y el 347: cómo se presentó, porque se cambia por la misma vía")
            x.add_argument("--devuelta", choices=("si", "no"), help="si lo presentado pedía una devolución: si ya ha llegado")
            x.add_argument("--iban", default="", help="la cuenta para lo que haya que devolver")
            x.add_argument("--domiciliada", action="store_true", help="lo presentado está domiciliado y aún no se ha cobrado")
            g = x.add_mutually_exclusive_group()
            g.add_argument("--presentada", action="store_true", help="apunta que la corrección ya está presentada (o pedida)")
            g.add_argument("--igual", action="store_true", help="apunta que lo que se presentó ya llevaba este cambio: no hay nada que corregir")
            g.add_argument("--deshacer", action="store_true", help="quita la última corrección apuntada")
        if f is entregar:
            x.add_argument("zip", type=Path, help="el fichero .zip que se crea, fuera de la carpeta del cliente")
        if f is borrar:
            x.add_argument("--despacho", type=Path, help="fichero del despacho (por defecto ~/.config/facturas/despacho.json)")
        if f is presentados:
            x.add_argument("justificantes", nargs="+", type=Path, help="los PDF de la presentación (303, 130, 111 y 115) o los ficheros .txt (también el 131 y el 303 de módulos)")
        if f is venir:
            x.add_argument("ficheros", nargs="+", type=Path, help="los libros (Excel o CSV) y lo presentado (los PDF de Hacienda o sus .txt)")
            x.add_argument("--mirar", action="store_true", help="solo dice lo que traen y si cuadra: no trae nada")
            x.add_argument("--de", choices=("ingresos", "gastos"), default="", help="de qué es el libro que no lo dice")
            x.add_argument("--sustituir", action="store_true", help="cambia por lo del libro lo ya escrito en esos trimestres y las compras que vinieron de otro y nadie ha revisado")
        if f in (ingresos, gastos):
            x.add_argument("libro", type=Path, help="el Excel del libro")
            x.add_argument("--sustituir", action="store_true", help="cambia lo ya escrito en esos trimestres")
        if f is juntar:
            x.add_argument("de", nargs="+", type=Path, help="las carpetas que se juntan")
        if f is recibidas:
            x.add_argument("que", choices=("ver", "consultar", "descargar", "pagada", "rechazada", "no-pagada", "no-rechazada"))
            x.add_argument("numserie", nargs="?", help="con pagada, rechazada…: el número de la factura del proveedor")
            x.add_argument("--nif", help="con pagada, rechazada…: el NIF del proveedor, si hay dos facturas con el mismo número")
            x.add_argument("--fecha-factura", type=_dia, help="si hay dos con el mismo número")
            x.add_argument("--desde", type=_dia, help="con «consultar»: fecha de expedición desde (10/05/2026; por defecto, un mes antes)")
            x.add_argument("--hasta", type=_dia, help="con «consultar»: hasta (por defecto, hoy)")
            x.add_argument("--fecha", type=_dia, help="la del pago o del rechazo (por defecto, hoy)")
            x.add_argument("--vencimiento", type=_dia, help="con «pagada»: el del plazo de pago (10/05/2026; obligatorio)")
            x.add_argument("--motivo", choices=("01", "02"), help="con «rechazada»: 01 comercial; 02 consumo particular o no afectado a la actividad")
            x.add_argument("--certificado"), x.add_argument("--clave")
        if f is sii:
            x.add_argument("ejercicio", type=int, help="por ejemplo, 2026")
            x.add_argument("que", choices=("ver", "xml", "enviar"), nargs="?", default="ver")
            x.add_argument("--salida", type=Path, default=Path("sii"), help="con «xml»: la carpeta donde se escriben")
            x.add_argument("--certificado", help="el certificado electrónico: el fichero .p12 o .pfx, o en PEM"), x.add_argument("--clave", help="su clave privada, si el certificado va en PEM")
        if f is emitidas:
            x.add_argument("que", choices=("estado", "enviar", "corregir", "facturae", "ubl", "spfe-validar", "spfe-enviar", "spfe-anular",
                                           "spfe-estado", "presupuestos", "repetir", "ticketbai", "cobros", "cobrada"))
            x.add_argument("--todas", action="store_true", help="con «repetir»: emite todas las facturas que se repiten y tocan")
            x.add_argument("--licencia", help="con «ticketbai»: la LicenciaTBAI que da la Hacienda Foral de Gipuzkoa")
            x.add_argument("--motivo", help="con «spfe-anular»: por qué no debió emitirse")
            x.add_argument("--como", choices=("cobrada", "impagada", "no cobrada", "no impagada"), help="con «spfe-estado»")
            x.add_argument("--fecha", type=_dia, help="con «spfe-estado»: la del cobro o el vencimiento impagado (10/05/2026); con «cobrada», el día del cobro (si no, hoy)")
            x.add_argument("--importe", help="con «cobrada»: cuánto (si no, lo que queda)")
            x.add_argument("--medio", default="", choices=("transferencia", "efectivo", "tarjeta", "domiciliacion", "cheque", ""), help="con «cobrada»: cómo se cobró")
            x.add_argument("numserie", nargs="?", help="con «corregir»: la factura rechazada, por ejemplo F2026-00002; con «facturae», la que se saca; con «cobrada», la que se cobró")
            x.add_argument("--dir3", nargs=3, metavar=("OFICINA", "ORGANO", "UNIDAD"),
                           help="con «facturae», para FACe: los códigos DIR3 de oficina contable, órgano gestor y unidad tramitadora")
            x.add_argument("--sin-firmar", action="store_true", help="con «facturae»: sin firmar, para firmarla con otro programa")
            x.add_argument("--salida", type=Path, help="con «facturae»: el fichero .xsig (o .xml sin firmar) que se escribe")
            for c in ("nombre", "nif", "pais", "direccion"):
                x.add_argument(f"--{c}", default="", help="con «corregir»: el dato bueno del cliente")
            x.add_argument("--certificado", help="el certificado electrónico: el fichero .p12 o .pfx, o en PEM")
            x.add_argument("--clave", help="su clave privada, si el certificado va en PEM")
        if f in (año, renta, contabilidad, cuentas_anuales, deposito, exportar, saldos, cierre):
            x.add_argument("ejercicio", type=int, help="por ejemplo, 2026")
        if f is deposito:
            x.add_argument("--con-pendientes", action="store_true", help="lo prepara aunque en ese año quede algo por mirar (facturas sin revisar, el banco sin extracto…)")
        if f is exportar:
            x.add_argument("--formato", choices=("sage50", "excel"), default="excel")
            x.add_argument("--digitos", type=int, default=8, help="cifras de las subcuentas en el otro programa (por defecto, 8)")
        if f is saldos:
            x.add_argument("balance", type=Path, help="el balance de sumas y saldos (Excel o CSV) del otro programa")
            x.add_argument("--sustituir", action="store_true", help="cambia la apertura ya escrita")
        if f is incluidas:
            x.add_argument("ejercicio", type=int, help="por ejemplo, 2026")
            x.add_argument("libro", type=Path, help="el libro de facturas recibidas en Excel (con la fecha de registro o contabilización)")
        if f is tipos:
            x.add_argument("ejercicio", type=int, help="por ejemplo, 2026")
            x.add_argument("libro", type=Path, help="el Excel del libro de gastos")
        if f is revisar:
            x.add_argument("--usuario", help="si la carpeta es de un despacho con usuarios: quién la abre")
            x.add_argument("--despacho", type=Path, help="fichero del despacho (por defecto ~/.config/facturas/despacho.json)")
            x.add_argument(
                "--puerto", type=int, default=8347
            )  # propio: en 8765 el navegador guarda la web de tacografo
            x.add_argument("--no-abrir", action="store_true")
    x = s.add_parser(
        "declaracion",
        help="solo quien fabrica el programa: sus datos y la declaración responsable de esta versión",
    )
    x.set_defaults(hacer=declaracion)
    for c, ayuda in (
        ("nombre", "nombre y apellidos o razón social"),
        ("nif", "NIF"),
        ("direccion", "dirección postal completa de contacto"),
    ):
        x.add_argument(f"--{c}", help=ayuda)
    x.add_argument(
        "--suscribir",
        metavar="LUGAR",
        help="la suscribes hoy en ese lugar (pide confirmarlo en el terminal)",
    )
    x.add_argument(
        "--pdf", type=Path, help="guarda la declaración en PDF en ese fichero"
    )
    x = s.add_parser(
        "despacho",
        help="los clientes del despacho: alta, baja, lista, tablero y registro de lo que hace el agente",
    )
    x.set_defaults(hacer=despacho)
    x.add_argument("que", choices=("ver", "alta", "baja", "tablero", "registro", "usuarios", "usuario-alta", "usuario-baja", "marca", "honorarios", "recuperar"),
                   help="recuperar: pone la última copia buena de la lista, si no se puede leer")
    x.add_argument(
        "clave",
        nargs="?",
        help="con alta y baja: la clave del cliente; con usuario-alta y usuario-baja, la del usuario (minúsculas, cifras y guiones)",
    )
    x.add_argument(
        "carpeta", nargs="?", type=Path, help="con alta: la carpeta del cliente"
    )
    x.add_argument(
        "--despacho",
        type=Path,
        help="fichero del despacho (por defecto ~/.config/facturas/despacho.json)",
    )
    x.add_argument("--nombre", help="con usuario-alta: nombre de la persona; con marca: el del despacho, como lo verán sus clientes")
    x.add_argument("--color", help="con marca: el color del despacho, como #RRGGBB (se oscurece si hace falta para que se lea)")
    x.add_argument("--logo", type=Path, help="con marca: un PNG o JPEG de hasta 300 KB")
    x.add_argument("--quitar", action="store_true", help="con marca: vuelve a la del programa; con honorarios devolver: el banco no lo ha devuelto, se marcó por error")
    x.add_argument("--seguro", action="store_true", help="con baja y con honorarios poner o remesa: hazlo aunque quede algo por facturar, por cobrar o por mirar, sin preguntar")
    x.add_argument("--cliente", help="con honorarios poner o emitir: la clave del cliente")
    for c in ("importe", "periodo", "desde", "iva", "retencion", "direccion", "concepto", "baja-desde"):
        x.add_argument(f"--{c}", help="con honorarios poner: " + {"importe": "sin IVA, de cada periodo (vacío: ya no se le cobra nada)", "periodo": "mensual, trimestral o anual",
                                                                  "desde": "primer mes que se cobra (01/2026)", "iva": "21 por defecto",
                                                                  "retencion": "%% de IRPF (15 si el despacho es un profesional y el cliente una empresa)",
                                                                  "direccion": "domicilio del cliente para la factura", "concepto": "texto de la factura",
                                                                  "baja-desde": "último mes que se cobra (12/2026)"}[c])
    x.add_argument("--importe-desde", help="con honorarios poner, al cambiar el importe: el primer mes que se cobra el nuevo (02/2027); lo de antes sigue a su precio")
    x.add_argument("--factura", help="con honorarios cobrar o devolver: el número de la factura (F2026-00003)")
    x.add_argument("--iban", help="con honorarios poner: el IBAN del cliente para domiciliar; con honorarios acreedor: el del despacho")
    x.add_argument("--mandato", help="con honorarios poner: la referencia del mandato SEPA que firmó el cliente")
    x.add_argument("--mandato-fecha", type=_dia, help="con honorarios poner: el día en que lo firmó (15/01/2026)")
    x.add_argument("--bic", help="con honorarios acreedor: el BIC del banco del despacho (opcional)")
    x.add_argument("--sufijo", help="con honorarios acreedor: el sufijo del identificador de acreedor que da el banco (000 por defecto)")
    x.add_argument("--remesa", help="con honorarios abonar: la remesa (REM-…) que ha abonado el banco; con anular, la que no se ha mandado")
    x.add_argument("--fecha", type=_dia, help="con honorarios cobrar: el día del cobro (vacío: no cobrada)")
    x.add_argument("--rol", help="con usuario-alta: titular, contable o consulta")
    x.add_argument("--clientes", default="", help="con usuario-alta: claves de los clientes que lleva, separadas por comas")
    x = s.add_parser("version", help="la versión del programa, lo que cambia en ella y si su declaración responsable está suscrita")
    x.set_defaults(hacer=version)
    x.add_argument("--todas", action="store_true", help="los cambios de todas las versiones, no solo de esta")
    x = s.add_parser("abrir", help="la puerta del programa en el navegador: elegir cliente, abrir otra carpeta o empezar una nueva (lo mismo sin orden)")
    x.set_defaults(hacer=abrir)
    x.add_argument("--puerto", type=int, default=8346)
    x.add_argument("--no-abrir", action="store_true")
    x.add_argument("--despacho", type=Path, help="fichero del despacho (por defecto ~/.config/facturas/despacho.json)")
    x = s.add_parser("comprobar", help="comprueba que este ordenador tiene lo que necesita el programa y dice cómo instalar lo que falte")
    x.set_defaults(hacer=comprobar)
    x = s.add_parser("fallos", help="los fallos del programa apuntados en este ordenador, sin datos de clientes (para mandarlos a soporte)")
    x.set_defaults(hacer=fallos_)
    x.add_argument("--borrar", action="store_true")
    x = s.add_parser("portal", help="portal del cliente: servirlo, o crear o anular el enlace de un cliente")
    x.set_defaults(hacer=portal)
    x.add_argument("que", choices=("servir", "enlace", "anular"))
    x.add_argument("clave", nargs="?", help="con enlace y anular: la clave del cliente")
    x.add_argument("--base", default="http://127.0.0.1:8350", help="con enlace: la dirección con la que el cliente llega al portal")
    x.add_argument("--host", default="127.0.0.1", help="con servir: dónde escucha (por defecto, solo este ordenador)")
    x.add_argument("--puerto", type=int, default=8350)
    x.add_argument("--despacho", type=Path, help="fichero del despacho (por defecto ~/.config/facturas/despacho.json)")
    x = s.add_parser(
        "mcp",
        help="servidor MCP para el agente de IA del contable (por stdio): consulta y deja propuestas",
    )
    x.set_defaults(hacer=mcp)
    x.add_argument(
        "--despacho",
        type=Path,
        help="fichero del despacho (por defecto ~/.config/facturas/despacho.json)",
    )
    x.add_argument("--usuario", help="si el despacho tiene usuarios: de quién es el agente")
    a = p.parse_args(sys.argv[1:] or ["abrir"])  # sin orden: la puerta del programa
    if a.hacer is declaracion:
        return declaracion(a)
    if a.hacer in (fallos_, comprobar, version):
        return a.hacer(a)
    if a.hacer is abrir:
        os.umask(0o077)
        return abrir(a)
    if a.hacer in (despacho, mcp, portal):
        os.umask(0o077)
        return a.hacer(a)
    if a.hacer not in (ejemplo, juntar) and not a.carpeta.is_dir():
        sys.exit(f"No existe la carpeta {a.carpeta}")
    os.umask(0o077)
    a.hacer(a)


def fallos_(a):
    from . import fallos

    if a.borrar:
        fallos.fichero().unlink(missing_ok=True)
        return print("Registro de fallos borrado.")
    hay = fallos.leer()
    for x in hay:
        print(f"{x['cuando']}  v{x['version']}  {x['donde']}  {x['error']}\n    " + "\n    ".join(x["pasos"]))
    print(f"{len(hay)} fallos apuntados en {fallos.fichero()}. No llevan datos de ningún cliente: se pueden mandar a soporte tal cual."
          if hay else "No hay fallos apuntados.")


def entregar(a):
    from .conservar import NoSePuede, entregar as hacer, plazo

    if not (a.carpeta / ".facturas" / "negocio.json").exists():
        sys.exit(f"{a.carpeta} no es la carpeta de un cliente.")
    b = Bandeja(a.carpeta)
    try:
        r = hacer(b, a.zip)
    except NoSePuede as e:
        sys.exit(str(e))
    p = plazo(b)
    print(f"{r['ficheros']} ficheros en {r['fichero']}", f"SHA-256: {r['sha256']}", sep="\n")
    if p["hasta"]:
        print(f"El negocio tiene que guardarlos al menos hasta el {p['hasta']:%d/%m/%Y} (lo dice el LEEME.txt del ZIP).")


def recuperar(a):
    from .lanzador import Lanzador
    from .recuperar import propuesta

    if not (a.carpeta / ".facturas").is_dir():
        sys.exit(f"En {a.carpeta} no hay datos del programa.")
    p = propuesta(a.carpeta)
    if not p["mal"]:
        return print("Los datos de esta carpeta se leen bien: no hay nada que recuperar.")
    print(*p["mal"], sep="\n")
    if a.mirar:
        return
    try:
        hecho = Lanzador(a.despacho).recuperar(a.carpeta.resolve(), a.usuario or "")
    except ValueError as e:
        sys.exit(str(e))
    print("", *hecho, sep="\n")


def borrar(a):
    """La carpeta entera de un cliente, fuera del despacho y de los últimos abiertos. Solo en persona, desde un terminal."""
    from .conservar import NoSePuede, borrar as hacer, plazo, se_puede_borrar
    from .despacho import Despacho
    from .lanzador import olvidar

    if not (a.carpeta / ".facturas" / "negocio.json").exists():  # abrirla con Bandeja la convertiría en una
        sys.exit(f"{a.carpeta} no es la carpeta de un cliente.")
    b = Bandeja(a.carpeta)
    puede, porque = se_puede_borrar(b)
    if not puede:
        sys.exit(f"No se borra: {porque}")
    nombre = b.negocio.get("nombre") or a.carpeta.name
    print(f"Se borrará entera la carpeta {a.carpeta.resolve()} ({nombre}): facturas, banco, lo escrito a mano y lo preparado. {porque}")
    for x in plazo(b)["avisos"]:
        print("Ojo:", x)
    if not sys.stdin.isatty():
        sys.exit("Borrar un cliente se hace en persona: desde un terminal.")
    if input(f"Para borrarlo, escribe su nombre tal cual («{nombre}»): ").strip() != nombre:
        sys.exit("No se ha borrado nada.")
    d = Despacho(a.despacho)
    carpeta = d.como_consta(a.carpeta.resolve())
    try:
        hacer(b)
    except NoSePuede as e:
        sys.exit(f"No se borra: {e}")
    for c in d.clientes():
        if Path(c["carpeta"]).resolve() == carpeta:
            d.baja(c["clave"])
            print(f"Dado de baja del despacho: {c['clave']}.")
    if str(carpeta) in d.reservadas():
        d.apartar(str(carpeta), False)
    olvidar(carpeta)
    print("Borrado.")


def version(a):
    from .declaracion import suscrita
    from .version import FECHA, NOMBRE, VERSION, caducidad, novedades, vale_hasta

    firma = suscrita()
    print(f"{NOMBRE} {VERSION}, del {'-'.join(reversed(FECHA.split('-')))}; vale hasta el {vale_hasta():%d-%m-%Y}")
    if caducidad():
        print(caducidad())
    print("Declaración responsable de esta versión: " + (f"suscrita el {fecha_escrita(firma['fecha'])} en {firma['lugar']}." if firma else
          "SIN SUSCRIBIR: hasta que la suscriba quien fabrica el programa, solo se emite en el entorno de pruebas de la AEAT."))
    for v, fecha, cambios in novedades() if a.todas else novedades()[:1]:
        print(f"\nVersión {v} ({'-'.join(reversed(fecha.split('-')))}):")
        for c in cambios:
            print(textwrap.fill(c, 110, initial_indent="  - ", subsequent_indent="    "))


def abrir(a):
    from .lanzador import Lanzador, servidor

    l = Lanzador(a.despacho)
    _servir(a, lambda puerto: servidor(l, puerto), ("puerta", l.despacho.fichero.resolve(), os.environ.get("FACTURAS_MAQUINA", "")), "",
            "Facturas abierto en {} (Ctrl+C para cerrarlo)")


def comprobar(a):
    from .instalacion import comprobar as revisar_todo

    filas, falta = revisar_todo()
    for que, bien, detalle in filas:
        print(f"{'✓' if bien else '✗'} {que:<22} {detalle}")
    print("\nFalta algo imprescindible: instálalo antes de usar el programa." if falta else "\nTodo lo imprescindible está.")
    sys.exit(1 if falta else 0)


def _en_utf8():
    """Lo que se guarda va en UTF-8, y Python lee con la codificación del sistema: en Windows (instalado a mano; el instalador ya lo abre
    así), «Peña» se leía «PeÃ±a» y se volvía a guardar mal, y con una «Á» no se abría la carpeta. Se vuelve a llamar en modo UTF-8."""
    if not sys.flags.utf8_mode and locale.getencoding().lower().replace("-", "") != "utf8":
        try:
            sys.exit(subprocess.call([sys.executable, "-X", "utf8", "-m", "facturas", *sys.argv[1:]]))
        except KeyboardInterrupt:  # Ctrl + C cierra los dos
            sys.exit(0)


def _main():
    from .formato import CarpetaNueva
    from .instalacion import al_path

    _en_utf8()
    al_path()
    try:
        main()
    except CarpetaNueva as e:  # una carpeta de un programa más nuevo: se dice, sin volcado
        sys.exit(str(e))
    except (KeyboardInterrupt, SystemExit):
        raise
    except Exception as e:  # noqa: BLE001
        from . import fallos

        if dicho := fallos.del_ordenador(e):  # el disco lleno, el Excel abierto en otro programa o los datos estropeados: no es el programa
            sys.exit(f"{dicho} O, desde aquí: {ORDEN} recuperar <carpeta>" if "estropeados" in dicho else dicho)
        fallos.apuntar(e, "orden " + " ".join(sys.argv[1:2]))
        raise


if __name__ == "__main__":
    _main()
