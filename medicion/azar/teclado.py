"""Lo que se escribe mal: se abre la pantalla de un negocio al azar y se le manda lo de siempre con casillas quitadas o cambiadas por cualquier cosa. Puede
contestar que no vale, pero no fallar (500), ni dejar una pantalla que ya no se abre, ni dar algo que no es un número. `--solo trimestre banco`: solo
las rutas que llevan eso."""

import copy
import http.client
import json
import threading
from collections import Counter

from .comun import cif, dni
from .mundo import AÑO, Mundo

BASURA = ["", " ", "0", "-0", "1.234,56", "1,234.56", "1e400", "1e-9", "NaN", "nan", "inf", "-inf", "Infinity", "∞", "abc", "—", "31/02/2026", "29/02/2026", "2026-13-01", "0000-00-00", "9999-12-31",
          "01/01/0001", "1/1/26", "2026-1-5", "2026-06-31", "=1+1", "<b>x</b>", "'; DROP TABLE facturas; --", "\x00", "\x07", "\ud800", "😀" * 50, "a" * 5000, "9" * 30, "9" * 400, "0,001", "-5", "+5", "5-", "5 5",
          "١٢٣", "½", "²", "५", "1_000", "0x10", "1,2,3", "1.2.3", "..", ",", "-", "%", "21%", "100 %", "ES", "ES00", "00000000T", "B00000000", "\n", "a\nb", "\t", "\u00a0", "\u200b", "2026-02-10: 5; 2026-02-11", "10/05/2026: -3",
          None, True, False, 0, -1, 1.5, 1e308, -1e308, 1e-320, 10**30, -(10**30), 10**400, [], {}, [1], [None], [[]], {"a": 1}, {"": {}}, float("nan"), float("inf")]
LEER = ["facturas", "perfil", "resumen", "pasos", "decidir", "emitir", "spfe", "almacen", "sii", "tesoreria", "banco", "propuestas", "portal", "copias", "conservar", *(f"trimestre/{AÑO}/{t}" for t in (1, 2, 3, 4)),
        f"trimestre/{AÑO + 1}/1", f"contabilidad/{AÑO}", f"contabilidad/{AÑO}?hasta={AÑO}-06-30", f"contabilidad/{AÑO}/diario", f"contabilidad/{AÑO}/cierre", f"contabilidad/{AÑO + 1}",
        f"deposito/{AÑO}", f"anual/{AÑO}"]
CLIENTE = {"nombre": "Hotel Ficticio SL", "nif": cif("B", 31001), "pais": "", "direccion": "Calle Inventada, 3, 28001 Madrid"}
FACTURA = {"tipo": "F1", "cliente": CLIENTE, "lineas": [{"concepto": "Trabajo", "cantidad": "1", "precio": "100", "tipo": "21"}], "retencion": "", "fecha_operacion": "", "fondos": []}
FONDO = {"clase": "suplido", "fecha": "2026-02-01", "importe": "50,00", "nombre": CLIENTE["nombre"], "nif": CLIENTE["nif"], "concepto": "Tasa", "tercero": "Tesoro Público", "nif_tercero": "", "medio": "banco"}
RECIBO = {"vendedor": {"nombre": "Huerta Imaginaria", "nif": "00000023T", "direccion": "Camino Inventado, 2, 28001 Madrid"}, "clase": "agricola", "lugar": "En la finca", "entrega": "2026-02-01",
          "fecha": "2026-02-02", "lineas": [{"concepto": "Tomates", "cantidad": "1.000", "precio": "0,85"}], "retencion": "2"}
# lo que se manda siempre igual; lo que depende de lo que haya en la carpeta, en `Pantalla.cuerpo`
FIJO = {
    "emitir/recibo": {"recibo": RECIBO}, "emitir/recibo-anular": {"numserie": "RA2026-00001"},
    "emitir/nueva": {"factura": FACTURA}, "emitir/cobro-quitar": {"n": 1}, "emitir/cobradas-hasta": {"fecha": "2026-03-01"}, "emitir/bloquear": {}, "emitir/desbloquear": {"contraseña": "x"}, "emitir/enviar": {},
    "emitir/ajustes": {"ajustes": {"direccion": "Calle Inventada, 1, 28001 Madrid", "hosteleria": False, "entorno": "pruebas", "plazo": "30", "iban": "ES9121000418450200051332"}},
    "emitir/presupuesto": {"factura": FACTURA, "validez": "30", "numero": ""}, "emitir/presupuesto-estado": {"numero": "P2026-00001", "estado": "aceptado"}, "emitir/presupuesto-borrar": {"numero": "P2026-00001"},
    "emitir/presupuesto-facturar": {"numero": "P2026-00001", "fecha_operacion": "", "con_fondos": True}, "emitir/recurrente-quitar": {"id": 1}, "emitir/recurrentes-emitir": {"cuales": [[1, "2026-01"]]},
    "emitir/recurrente": {"nombre": "Cuota", "factura": FACTURA, "periodo": "mensual", "desde": "2026-01-01", "hasta": "", "activa": True, "con_periodo": True, "id": ""},
    "almacen/articulo": {"articulo": {"codigo": "A1", "nombre": "Silla", "precio": "10", "tipo": "21", "minimo": "2"}, "viejo": ""}, "almacen/quitar": {"codigo": "A1"}, "almacen/borrar": {"n": 1},
    "almacen/entrada": {"entrada": {"codigo": "A1", "fecha": "2026-02-01", "cantidad": "5", "coste": "3", "tipo": "compra"}}, "tesoreria/guardar": {"saldo": "1000", "fecha": "2026-12-01", "colchon": "500"},
    "presentado": {"año": AÑO, "claves": ["190"], "si": True}, "trimestre/presentado": {"año": AÑO, "t": 2}, "trimestre/deshacer": {"año": AÑO, "t": 2}, "trimestre/mes-presentado": {"año": AÑO, "t": 1, "periodo": "01"},
    "portal/pedir": {"texto": "La factura de la luz", "clave": ""}, "portal/cerrar": {"id": 1}, "portal/enlace": {"base": "https://ejemplo.es"}, "copias/volver": {"id": "x"}, "nivel": {"nivel": "completo"},
    "propuestas/rechazar": {"id": 1, "nota": "x"}, "propuestas/aceptar": {"id": 1}, f"contabilidad/{AÑO}/exportar": {"formato": "sage50", "digitos": 8}, "sii/enviar": {"año": AÑO},
}
# cuántas veces de más sale lo que tiene más casillas o hace más cosas
MAS = {"trimestre/guardar": 10, "anual/bienes": 3, "anual/terceros": 2, "anual/renta": 3, f"contabilidad/{AÑO}/apertura": 2, f"contabilidad/{AÑO}/ajustes": 2, "emitir/nueva": 3, "emitir/fondo": 2, "emitir/recibo": 3, "emitir/cobrada": 2, "emitir/ajustes": 2,
       "emitir/presupuesto": 2, "emitir/recurrente": 2, "aprobar": 3, "almacen/articulo": 2, "almacen/entrada": 2, "banco/extracto?misma=si": 3}
RUTAS = [*FIJO, "trimestre/guardar", "anual/bienes", "anual/terceros", "anual/renta", f"contabilidad/{AÑO}/apertura", f"contabilidad/{AÑO}/ajustes", f"contabilidad/{AÑO}/reparto", f"contabilidad/{AÑO}/dato",
         f"deposito/{AÑO}/guardar", f"deposito/{AÑO}/preparar", "banco/extracto?misma=si", "separar",
         *(f"emitir/{x}" for x in ("rectificar", "anular", "corregir", "recuperar-iva", "cobrada", "recordatorio", "facturae", "fondo", "fondo-quitar", "fondo-cerrar", "fondo-reabrir")), *(f"banco/{x}" for x in ("unir", "cobrar", "rechazar", "entrada", "no_lleva", "deshacer", "quitar", "aparte")),
         "aprobar", "comprobar", "apartar", "recuperar"]


class Pantalla:
    """La de un negocio, abierta: `pedir` da (código, respuesta)."""

    def __init__(self, m):
        from facturas import pantalla

        self.b, self.r, self.servidor = m.b, m.r, pantalla.servidor(m.b, 0)
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.servidor.shutdown(), self.servidor.server_close()

    def pedir(self, ruta, cuerpo=None):
        c = http.client.HTTPConnection("127.0.0.1", self.servidor.server_port, timeout=60)
        c.request("GET" if cuerpo is None else "POST", f"/api/{ruta}", cuerpo if cuerpo is None or isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode(), {"X-Facturas": "1"})
        r = c.getresponse()
        crudo, formato = r.read(), r.headers["Content-Type"] or ""
        c.close()
        return r.status, json.loads(crudo) if "json" in formato else crudo

    def cuerpo(self, ruta):
        """Lo que mandaría la pantalla, con lo que hay ahora en la carpeta."""
        b, r = self.b, self.r
        if ruta in FIJO:  # lo que se guarda entero, a veces con la «marca» de otra cosa (`a_la_vez.sigue_igual`)
            return FIJO[ruta] | (r.choice([{}, {"visto": "otra"}, {"visto": {"1": "otra"}}]) if ruta.startswith(("emitir/presupuesto", "emitir/recurrente", "almacen/articulo")) else {})
        que, _, cual = ruta.partition("/")
        if ruta == "trimestre/guardar":
            t = r.randrange(1, 5)
            v = self.pedir(f"trimestre/{AÑO}/{t}")[1]
            caja = {x["clave"]: x["valor"] or "" for x in v.get("caja") or []}
            visto = {**{k: v["marcas"][k] for k in ("ingresos", "otros", "participes")}, **{k: {c: x[c] for c in r.sample(sorted(x), min(2, len(x)))} for k, x in (("datos", v["datos"]), ("tratos", v["tratos"]), ("modulos", v["modulos"]), ("caja", caja))}}
            return {"año": AÑO, "t": t, "participes": v.get("participes") or [], "caja": caja, **{k: v[k] for k in ("version", "ingresos", "otros", "tratos", "datos", "modulos")},
                    **({"visto": {k: visto[k] for k in r.sample(sorted(visto), 3)}} if r.random() < .7 else {})}  # como la pantalla (lo que se ha tocado) o como una orden (todo)
        if ruta == "anual/bienes":
            horno = {"nombre": "Horno", "clase": "maquinaria", "fecha": "2026-02-01", "valor": "5000", "afecto": "100"}
            return {"año": AÑO, "version": b.bienes["version"], "bienes": b.bienes["lista"] or [horno]}
        if ruta == "anual/terceros":
            x = b.terceros
            trabaja = {"nombre": "INVENTADO UNO, LUIS", "clave": "A", "nacimiento": "1980", "situacion": "3", "contrato": "1", "seguridad_social": "100"}
            visto = {"declarante": {"telefono": x["declarante"].get("telefono", ""), "contacto": ""}, "provincias": dict(list(x["provincias"].items())[:1]), "locales": x.get("locales") or {}, "perceptores": {f"{dni(60001)}|nombre": ""}}
            return {"año": AÑO, "version": x["version"], "provincias": x["provincias"] or {cif("B", 21001): "28"}, "declarante": x["declarante"], "locales": x.get("locales") or {dni(21009): {"referencia": "1", "via": "Mayor"}}, "perceptores": {dni(60001): trabaja},
                    **({"visto": {k: visto[k] for k in r.sample(sorted(visto), 2)}} if r.random() < .7 else {})}
        if ruta == "anual/renta":
            suyos = {"nacimiento": "1980-01-01", "comunidad": "madrid", "hijos": "2", "retribuciones": "100", "planes": "1500", "donativos": "200", "conjunta": "", "alquiler": "6000"}
            escrito = b.hoja(AÑO).get("renta") or {}
            return {"año": AÑO, "version": b.hoja(AÑO)["version"], "renta": suyos, **({"visto": {c: escrito.get(c, "") for c in r.sample(sorted(suyos), 3)}} if r.random() < .7 else {})}
        if que == "contabilidad":
            v = self.pedir(f"contabilidad/{AÑO}")[1]
            if cual.endswith("apertura"):
                return {"version": (v.get("apertura") or {}).get("version"), "filas": [{"cuenta": "572", "debe": "1000", "haber": ""}, {"cuenta": "100", "debe": "", "haber": "1000"}]}
            if cual.endswith("ajustes"):
                apuntes = [{"cuenta": "694", "debe": "10", "haber": ""}, {"cuenta": "490", "debe": "", "haber": "10"}]
                return {"version": (v.get("ajustes") or {}).get("version"), "ajustes": [{"id": "", "fecha": f"{AÑO}-12-31", "concepto": "Ajuste", "apuntes": apuntes, "no_deduce": r.choice(["", "si"])}]}
            if cual.endswith("reparto"):  # lo de las reservas voluntarias, en dividendos
                x = (v.get("cuentas_anuales") or {}).get("reparto") or {}
                return {"version": x.get("version"), "filas": {"526" if c == "113" else c: f"{n:.2f}".replace(".", ",") for _, c, n in x.get("filas") or []}, "retencion": r.choice(["", "10"])}
            return {"campo": r.choice(["pendiente", "bases_negativas", "capital"]), "valor": r.choice(["0", "100,50", "3.000"])}
        if ruta == f"deposito/{AÑO}/preparar":
            return {"con_pendientes": True}
        if que == "deposito":
            v = self.pedir(f"deposito/{AÑO}")[1]
            junta = {"junta": "convocada", "junta_fecha": f"{AÑO + 1}-06-15", "votos": "mayoria", "a_favor": "60", "cargo": "secretario", "expedida": f"{AÑO + 1}-06-20"}
            return {"version": v.get("version"), "datos": {"registro": "28065", "domicilio": "Calle 1", "administradores": ["Uno Dos, Ana"]} | junta, "memoria": (v.get("memoria") or [["Uno", "Texto"]])[:3]}
        if "extracto" in ruta:
            linea = lambda: f"{r.randrange(1, 29):02d}/{r.randrange(1, 13):02d}/{AÑO};{r.choice(['Recibo Luz Imaginaria SA', 'Abono TPV', 'Transferencia Hotel Ficticio', 'Comisión'])};{r.choice(['-12,50', '100,00', '-1.200,00', 'x', '', '1e5'])};{r.choice(['1000,00', ''])}\n"
            return ("Fecha;Concepto;Importe;Saldo\n" + "".join(linea() for _ in range(6))).encode()
        factura = r.choice(b.todas())
        if que == "banco":
            m = r.choice(self.pedir("banco")[1].get("movimientos") or [{"id": 1}])
            i, visto = m["id"], r.choice([{}, {"visto": m.get("marca", "")}, {"visto": "otra"}])
            return visto | {"unir": {"id": i, "facturas": [factura["id"]], "con_diferencia": True}, "cobrar": {"id": i, "facturas": ["F2026-00001"], "con_diferencia": True}, "rechazar": {"id": i, "facturas": [factura["id"]]},
                    "entrada": {"id": i, "clase": "ventas"}, "no_lleva": {"id": i, "gasto": "G05"}, "deshacer": {"id": i}, "quitar": {"id": 1}, "aparte": {"que": factura["id"], "si": True}}[cual]
        if cual.startswith("fondo"):
            i, marca = r.choice([(x["id"], x["marca"]) for x in self.pedir("emitir")[1].get("fondos", {}).get("filas", [])] or [("", "")])
            return {"id": i} | r.choice([{}, {"visto": marca}, {"visto": "otra"}]) | {"fondo": {"id": r.choice([i, ""]), "fondo": FONDO}, "fondo-cerrar": {"fecha": f"{AÑO}-12-20", "medio": "banco"}}.get(cual, {})
        if que == "emitir":
            n = r.choice([f["numserie"] for f in self.pedir("emitir")[1].get("facturas", [])] or ["F2026-00001"])
            return {"numserie": n} | {"rectificar": {"lineas": [{"concepto": "Devolución", "cantidad": "1", "precio": "-10", "tipo": "21"}], "motivo": "x"}, "corregir": {"cliente": CLIENTE}, "recuperar-iva": {"motivo": "impago", "reclamada": True, "libre": True, "boe": ""},
                                      "cobrada": {"fecha": f"{AÑO}-06-01", "importe": "10", "medio": "efectivo"}, "facturae": {"dir3": {"oficina": "L01280796"}, "firmar": False}}.get(cual, {})
        visto = r.choice([{}, {"visto": factura.get("marca", "")}, {"visto": "otra"}])
        if ruta == "separar":
            return {"id": factura["id"], "empiezan": [1, 2]} | visto
        return {"id": factura["id"], "datos": factura["datos"], "con_avisos": True} | visto


def sitios(x, ruta=()):
    """Todos los sitios de un cuerpo donde hay algo."""
    for k, v in x.items() if isinstance(x, dict) else enumerate(x) if isinstance(x, list) else ():
        yield ruta + (k,)
        yield from sitios(v, ruta + (k,))


def estropea(x, r, veces):
    """(el cuerpo con `veces` casillas quitadas, añadidas o cambiadas, lo que se ha hecho)"""
    x, hecho = copy.deepcopy(x), []
    for _ in range(veces):
        if not (hay := [s for s in sitios(x) if s[-1] not in ("version", "t", "año") or r.random() < .05]):
            break
        *camino, k = r.choice(hay)
        donde, v, suerte = x, copy.deepcopy(r.choice(BASURA)), r.random()
        for paso in camino:
            donde = donde[paso]
        if isinstance(donde, dict) and suerte < .06:
            del donde[k]
            hecho.append(f"sin {'/'.join(map(str, (*camino, k)))}")
            continue
        if isinstance(donde, dict) and suerte < .1:
            k = r.choice(["x", "", "ñ" * 200, "__proto__", "0", "None"])
        donde[k] = v
        hecho.append(f"{'/'.join(map(str, (*camino, k)))[:80]} = {ascii(v)[:60]}")
    return x, "; ".join(hecho)


def no_es_un_numero(x):
    try:
        json.dumps(x, allow_nan=False)
    except ValueError:
        return True
    return False


def revisar(semilla, carpeta, solo=(), clase=None, pasos=60):
    from facturas import fallos

    m, mal, notas = Mundo(semilla, carpeta / "carpeta", clase=clase), [], Counter()
    m.crear()
    m.declara()
    r = m.r
    rutas = [x for x in RUTAS for _ in range(MAS.get(x, 1)) if not solo or any(y in x for y in solo)]
    por_donde = lambda: " < ".join(reversed((fallos.leer() or [{"pasos": ["?"]}])[-1]["pasos"][-3:])) + " " + (fallos.leer() or [{}])[-1].get("error", "")
    with Pantalla(m) as p:
        for paso in range(pasos):
            ruta = r.choice(rutas)
            cuerpo, hecho = p.cuerpo(ruta), "un extracto"
            if not isinstance(cuerpo, bytes):
                cuerpo, hecho = estropea(cuerpo, r, r.choice([0, 1, 1, 1, 2, 3]))
            codigo, dice = p.pedir(ruta, cuerpo)
            notas[f"{codigo}"] += 1
            if codigo not in (200, 400, 403, 404, 409):
                mal.append((f"{ruta} falla", f"{codigo} {por_donde()} · {hecho}"))
            if codigo != 200 and not (codigo == 400 and r.random() < .3):  # lo que se rechaza podría haberse guardado a medias
                continue
            suya = [f"trimestre/{AÑO}/{cuerpo['t']}"] if ruta == "trimestre/guardar" and cuerpo.get("t") in (1, 2, 3, 4) else []
            rotas = 0
            for g in suya + r.sample(LEER, 5) if paso % 8 else LEER:
                codigo, dice = p.pedir(g)
                if codigo != 200:
                    mal.append((f"{g} no se abre", f"{codigo} {por_donde()} · tras {ruta}: {hecho}"))
                elif no_es_un_numero(dice):
                    mal.append((f"{g} da algo que no es un número", f"tras {ruta}: {hecho}"))
                else:
                    continue
                rotas += 1
            if rotas:
                break
    return m.clase, mal, notas
