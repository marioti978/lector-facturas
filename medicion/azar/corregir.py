"""Lo ya presentado que cambia después y se corrige (`facturas.rectificar`), con negocios al azar. Recién presentado, no hay nada que corregir. Se
cambian cosas de los trimestres presentados —a veces, con el año siguiente ya empezado— y se corrige por orden, con su fichero, hasta que no queda nada.
Entonces todo tiene que decir lo mismo que si se hubiera presentado bien a la primera —la misma carpeta, vuelta a presentar de cero—: lo que vale de cada
declaración, lo pagado entre todas, lo que pasa al trimestre y al año siguientes y lo que se debe en la contabilidad. Y al deshacerlo vuelve lo que se
presentó. Con el año entero presentado, también lo que se presenta una vez al año (`facturas.sustitutivas`): hay que cambiarlo si su fichero saldría
distinto, y solo entonces."""

import json
import random
import re
import shutil
from collections import Counter
from datetime import date

from .comun import fallo
from .mundo import AÑO, CUENTA, TARDE, Mundo
from .negocios import cifras, del_fichero, distintas, en_el_fichero, igual, para_fichero

DESPUES = {1: (0, 5, 4), 2: (0, 8, 3), 3: (0, 11, 4), 4: (1, 2, 10)}  # cuándo se corrige, según el último trimestre presentado: (años más, mes, día)
DEBE = ("4700", "4709", "4750", "4751")  # lo que se debe a Hacienda y lo que debe ella


def modelo_de(que):
    return que.partition(":")[0]


class Presentado:
    """Un negocio con sus trimestres presentados: `hasta`, {año: hasta cuál}. Con `aparte`, también el 111 y el 115 del 4.º del primer año, por separado."""

    def __init__(self, b, hasta, aparte=False):
        self.b, self.hasta = b, {}
        for año, t in hasta.items():
            self.presenta(año, t, aparte and not self.hasta)

    def presenta(self, año, t, aparte=False):
        from facturas import cuentas

        self.hasta[año] = t
        cuentas.presentar(self.b, año, t)
        if aparte:
            cuentas.presentar_aparte(self.b, año, ["111 4T", "115 4T"], hoy=date(año, 12, 31))

    def hoy(self):
        """Un día en que ya ha pasado el plazo de lo último que se ha presentado."""
        (año, t) = max(self.hasta.items())
        mas, mes, dia = DESPUES[t]
        return date(año + mas, mes, dia)

    def declaraciones(self):
        """{(año, trimestre, declaración): sus casillas} de todo lo que consta como presentado."""
        from facturas.trimestre import trimestre_de

        sale = {}
        for año in self.hasta:
            suyas, sociedad = {}, self.b.hoja(año)["datos"].get("forma") == "sociedad"
            for q, c in self.b.cierres[año].items():
                suyas |= {(q, m): c.get(m) or {} for m in ("303", "111", "115")} | {(q, "130"): {} if sociedad else c.get("130") or {}}
                suyas |= {(q, f"130:{k}"): x for k, x in (c.get("participes") or {}).items()} | {(q, f"309:{k}"): x for k, x in (c.get("309") or {}).items()}
            for per, x in self.b.meses_303.get(año, {}).items():
                suyas[trimestre_de(per), f"303:{per}"] = x["303"]
            if self.b.meses_303.get(año):  # el del trimestre es solo su suma
                suyas = {k: x for k, x in suyas.items() if k[1] != "303"}
            for m in ("111", "115") if 4 not in self.b.cierres[año] else ():
                if x := self.b.otros_presentados.get(año, {}).get(f"{m} 4T"):
                    suyas[4, m] = x["casillas"]
            sale |= {(año, *k): x for k, x in suyas.items()}
        return sale

    def por_corregir(self, *sin):
        """[(año, lo de `rectificar.comparar`)] de todos sus años, sin los de esas clases."""
        from facturas import cuentas

        return [(año, x) for año in self.hasta for x in cuentas.preparar(self.b, año, 4)["por_corregir"] if x["clase"] not in sin]

    def marcas(self):
        return json.loads(json.dumps([self.b.cierres, self.b.meses_303, self.b.otros_presentados], default=str))


def familia(año, que):
    """De qué impuesto es, para sumar lo pagado: el 303 de todos los años (lo que queda a compensar pasa de uno a otro), el 130 de cada uno, cada clase de 309."""
    return "303" if modelo_de(que) == "303" else f"{que} de {año}"


def resultado(que, c):
    from facturas.libros import RESULTADO

    modelo = modelo_de(que)
    return round(c.get(RESULTADO["131" if modelo == "130" and "13" in c and "19" not in c else modelo]) or 0, 2)


def neto(declaraciones):
    """{impuesto: lo que se ha pagado menos lo que se ha pedido que devuelvan}, sin correcciones."""
    sale = Counter()
    for (año, _, que), c in declaraciones.items():
        sale[familia(año, que)] += max(0, resultado(que, c)) - (c.get("73") or 0 if modelo_de(que) == "303" else 0)
    return sale


# ---------------------------------------------------------------- qué cambia
def cambia(m, r, hasta):
    """Un cambio en algo de un trimestre presentado, como lo haría una persona. Qué ha sido, o "" si no había qué cambiar."""
    t = max(r.randrange(1, hasta + 1), m.primero)
    que = r.choice(["venta", "venta", "quita venta", "importe de una venta", "gasto", "quita gasto", "factura", "factura", "factura", "retención", "retención", "aparta", "trato", "tarde"])
    ligadas = {x.get("venta") for x in m.bienes}  # la venta de un bien va con su baja
    ventas = [x for x in m.ingresos[t] if x["numero"] not in ligadas]
    if que == "venta":
        m.venta(t)
    elif que in ("quita venta", "importe de una venta") and ventas:
        x = r.choice(ventas)
        if que == "quita venta":
            m.ingresos[t].remove(x)
        else:
            x["base"] = f"{float(x['base']) * r.choice([.5, 1.1, 2]):.2f}"
            x.pop("cobro", None)
    elif que == "gasto":
        m.gasto(t)
    elif que == "quita gasto" and m.otros[t]:
        m.otros[t].remove(r.choice(m.otros[t]))
    elif que in ("factura", "retención", "aparta"):
        normales = [x for x in m.b.todas() if x["estado"] == "aprobada" and x["datos"]["numero_factura"].startswith("C-") and x["datos"]["fecha"][:4] == str(m.año)
                    and (int(x["datos"]["fecha"][5:7]) + 2) // 3 <= hasta
                    and (que != "retención" or x["datos"]["retencion"])]
        if not normales:
            return ""
        x = r.choice(normales)
        d = json.loads(json.dumps(x["datos"]))
        if que == "aparta":
            m.b.decidir(x["id"], "apartada")
            return que
        k = r.choice([0, .5, 1]) if que == "retención" else r.choice([.5, 1.1, 3])
        d["retencion"] = round((d["retencion"] or 0) * k, 2)
        if que == "retención" and k == 1:  # escrita al 15 % la que iba al 19, o al revés: más no hay (y el 115 no admite más del 20 %)
            base = sum(l["base"] for l in d["iva"])
            d["retencion"] = round(base * (.15 if d["retencion"] > base * .17 else .19), 2)
        if que == "factura":
            for l in d["iva"]:
                l["base"], l["cuota"] = round(l["base"] * k, 2), round(l["cuota"] * k, 2)
            d["recargo"] = round((d["recargo"] or 0) * k, 2)
        d["total"] = round(sum(l["base"] + l["cuota"] for l in d["iva"]) + (d["recargo"] or 0) - d["retencion"], 2)
        m.b.decidir(x["id"], "aprobada", d)
    elif que == "trato" and m.tratos:
        x = m.tratos[r.choice(sorted(m.tratos))]
        x[r.choice(["iva", "gasto"])] = r.choice(["0", "50", "100"])
    elif que == "tarde":
        m.compra(t, r.choice(TARDE))
    else:
        return ""
    return que


# ---------------------------------------------------------------- se corrige
def corrige(p, r, hoy, notas, ficheros=None):
    """Corrige por orden todo lo que se puede. Devuelve (lo que ha ido mal, lo pagado de cada impuesto, [(año, trimestre, declaración)] en el orden en que se
    han corregido). `ficheros`: una lista donde dejar los de la sede, [(año, qué se corrige, lo que sale, nombre, texto)]."""
    from facturas import cuentas, rectificar

    b, mal, pagado, hechas, pedido = p.b, [], neto(p.declaraciones()), [], {}
    for k, c in p.declaraciones().items():  # lo que queda por llegar de una devolución: si no llega, la rectificativa la sustituye
        if modelo_de(k[2]) == "303" and c.get("73"):
            pedido[k] = c["73"]
    for _ in range(80):
        todo = p.por_corregir("sola", "externo")
        if not todo:
            return mal, pagado, hechas
        de_antes = {año: rectificar._del_año_pasado(b, año) for año in p.hasta}
        libres = [(año, x) for año, x in todo if not x["espera"] and not (x["modelo"] == "303" and de_antes[año])]
        if not libres:
            return [*mal, ("orden", f"todas esperan a otra: {[(año, x['t'], x['que'], x['espera']) for año, x in todo]}")], pagado, hechas
        año, x = r.choice(libres)  # entre las que no esperan a ninguna, da igual cuál se corrija antes
        q, que, clave = x["t"], x["que"], (año, x["t"], x["que"])
        devuelta = r.random() < .5
        numero = f"{x['modelo']}000000001"
        dice = {"justificante": numero + rectificar.control(numero), "devuelta": devuelta, "iban": CUENTA}
        caso = f"{que} del {q}T de {año} ({x['clase']})"
        pantalla = next((y for y in rectificar.ver(b, año, q, cuentas.preparar(b, año, q), hoy)["por"] if y["que"] == que), None)
        if not pantalla:
            mal.append(("pantalla", f"{caso}: no sale en su trimestre"))
        if clave in hechas:  # por orden, cada una se corrige una sola vez
            mal.append(("orden", f"{caso}: hay que corregirlo otra vez"))
        if x["clase"] in rectificar.CON_FICHERO and not x["sin_fichero"]:
            try:
                f, s = rectificar.fichero(b, año, q, que, dice, hoy)
                suyo = para_fichero(x["modelo"], x["ahora"])
                if x["clase"] == "rectificativa":
                    suyo |= {k: s["corrige"][k] for k in ("69", "70", "109", "71", "111")}
                elif x["clase"] == "complementaria":
                    suyo |= dict(zip(rectificar.DEDUCIR[x["modelo"]], (s["corrige"]["antes"], s["corrige"]["sale"])))
                texto = f.read_text("iso-8859-15")
                mal += [("fichero", y) for y in en_el_fichero(caso, del_fichero(texto, x["modelo"], año), suyo)]
                notas["fichero"] += 1
                notas.update(f"con la {k}" for k in ("70", "109", "111", "72", "73") if s["corrige"].get(k))
                if ficheros is not None:
                    ficheros.append((año, x, s, f.name, texto))
            except rectificar.NoSePuede as e:
                notas["sin fichero: " + re.sub(r"[\d.,]+", "N", str(e))[:110]] += 1
        y = rectificar.presentada(b, año, q, que, dice, hoy)
        notas[f"{x['modelo']} {x['clase']}"] += 1
        hechas.append(clave)
        pagado[familia(año, que)] += y["pagar"] - y["devolver"]
        if clave in pedido and not y.get("devuelta"):
            pagado[familia(año, que)] += pedido[clave]  # aquella devolución ya no llega: la pide entera la nueva
        pedido[clave] = y["devolver"] if x["modelo"] == "303" else 0
        if not pedido[clave]:
            del pedido[clave]
    return [*mal, ("orden", "no se acaba")], pagado, hechas


# ---------------------------------------------------------------- lo que se presenta una vez al año
# lo que Hacienda pide de cada uno y no sale de las cuentas: para todos, lo mismo
DE_CADA_UNO = {"provincia": "28", "nace": "1980", "situacion": "3", "contrato": "1", "gastos": "0", "inmueble": "1", "catastral": "9872023VH5797S0001WX", "via_tipo": "Calle",
               "via": "Inventada", "numero": "1", "local_provincia": "28", "municipio": "Madrid", "cp": "28001"}


def completa(b, año):
    """Escribe en «Año» lo que falta para los ficheros del 190, el 180 y el 347."""
    from facturas import cuentas

    a = cuentas.anual(b, año)
    suyos = {f["nif"]: DE_CADA_UNO | {"nombre": f["nombre"] if "," in f["nombre"] else f"Inventado, {f['nombre']}",
                                      "clave": f["de_oficio"] and "" or ("A00" if f["clase"] == "trabajo" else "G01")} for f in a["190"] if f["nif"]}
    cuentas.guardar_terceros(b, b.terceros["version"], {x["nif"]: "28" for x in a["347"] if x["nif"]}, b.terceros["declarante"], perceptores=suyos, año=año)


def ficheros_del_año(b, año):
    """{modelo: lo que dice su fichero} de los que se pueden hacer."""
    from facturas import cuentas, ficheros_aeat, sustitutivas

    sale = {"390": ficheros_aeat.hacer_anual(b, año)[0]}
    for modelo in sustitutivas.INFORMATIVAS:
        f, _ = cuentas.fichero_informativa(b, año, modelo)
        sale[modelo] = f and f.read_bytes()
    return {k: x for k, x in sale.items() if x}


def lo_del_año(b, año, entonces, r, notas):
    """Lo que está mal al cambiar lo del año ya presentado. `entonces`: los ficheros con que se presentó."""
    from facturas import cuentas, ficheros_aeat, rectificar, sustitutivas

    ahora, hechos = ficheros_del_año(b, año), []
    for x in cuentas.anual(b, año)["sustituir"]:
        modelo, numero = x["modelo"], f"{x['modelo']}{año}000001"
        if x["espera"]:
            yield f"{modelo}: espera al {x['espera']}, que ya está corregido"
            continue
        if entonces.get(modelo) and ahora.get(modelo) and (entonces[modelo] != ahora[modelo]) != bool(x["filas"]):
            yield f"{modelo}: su fichero {'cambia' if entonces[modelo] != ahora[modelo] else 'no cambia'}, y dice que {sustitutivas.cambian(x)}: {x['filas'][:3]}"
        if not x["filas"]:
            continue
        via = r.choice(sustitutivas.VIAS)
        if not x["nadie"] and modelo != "100" and (modelo == "390" or via == "fichero"):
            try:
                f, _ = sustitutivas.fichero(b, año, modelo, numero)
                crudo = f.read_bytes()
                if modelo == "390":  # el mismo, con la marca y el número de aquel
                    de, a = (ficheros_aeat.leer(y, "390", año) for y in (ahora[modelo], crudo.decode("iso-8859-15")))
                    dif = {k[1]: y for k, y in a[0].items() if de[0].get(k) != y}
                    bien = a[1] == de[1] and dif == {23: "1", 25: numero}
                else:
                    dif = crudo[107:135].decode()
                    bien = dif == f"{modelo}{año}000002 S{numero}" and crudo[:107] + crudo[135:] == ahora[modelo][:107] + ahora[modelo][135:]
                if not bien:
                    yield f"{modelo}: el fichero sustitutivo no es el de ahora con el número del que sustituye: {dif}"
                notas["fichero sustitutivo"] += 1
            except rectificar.NoSePuede as e:
                notas["sin fichero sustitutivo: " + re.sub(r"[\d.,]+", "N", str(e))[:110]] += 1
        y = sustitutivas.presentada(b, año, modelo, via, numero)
        notas[f"{modelo} {y['clase']}"] += 1
        hechos.append(modelo)
    if quedan := [(x["modelo"], x["filas"][:2]) for x in cuentas.anual(b, año)["sustituir"] if x["filas"]]:
        yield f"cambiado, y sigue habiendo que cambiar {quedan}"
    for modelo in reversed(hechos):
        sustitutivas.deshacer(b, año, modelo)


def revisar(semilla, carpeta, solo=(), clase=None):
    from facturas import cuentas, para_decidir, partidas, rectificar, renta, resumen, sustitutivas
    from facturas.bandeja import Bandeja

    m, r, ra = Mundo(semilla, carpeta / "carpeta", clase=clase).crear(0).declara(), random.Random(f"corregir {semilla}"), random.Random(f"dos {semilla}")
    b, notas, mal, suyos = m.b, Counter(), [], [m]

    def di(que, texto):
        if not solo or que in solo:
            mal.append((que, texto))

    hasta = max(r.choice([1, 2, 2, 3, 3, 4]), m.primero)
    aparte = hasta == 3 and r.random() < .4
    if hasta == 4 and ra.random() < .5:  # la devolución del IVA, que solo se pide con el último
        m.datos["devolucion"] = CUENTA
        m.guarda()
    p = Presentado(b, {AÑO: hasta}, aparte)
    if hasta == 4 and ra.random() < .6:  # con el año siguiente ya empezado
        suyos.append(Mundo(semilla + 500_000, carpeta / "carpeta", AÑO + 1, antes=m).crear(0).declara())
        p.presenta(AÑO + 1, ra.choice([1, 2]))
        notas["con el año siguiente"] += 1
    ultimo, hasta = max(p.hasta.items())  # el último año con algo presentado, y hasta dónde
    if sobra := p.por_corregir():
        di("recién presentado", f"{[(año, x['t'], x['que'], x['era'], x['es'], x['cambia'][:4]) for año, x in sobra]}")
    del_año = {}
    if p.hasta[AÑO] == 4:
        completa(b, AÑO)
        del_año = ficheros_del_año(b, AÑO)
        son = [x for x in sustitutivas.INFORMATIVAS if x in del_año]
        son = ["390"] * cuentas.con_fichero_390(cuentas.preparar(b, AÑO, 4)["datos"]) + son + ["100"] * (m.clase not in ("sociedad", "atribucion"))
        if son:
            cuentas.presentar_aparte(b, AÑO, son, hoy=date(AÑO + 1, 1, 20))
        lista = cuentas.anual(b, AÑO)["sustituir"]
        if [x["modelo"] for x in lista] != son or any(x["filas"] or x["sin_foto"] for x in lista):
            di("lo del año", f"recién presentado {son}: {[(x['modelo'], x['filas'][:2], x['sin_foto']) for x in lista]}")
    presentado = p.marcas()
    que = []
    for _ in range(r.randrange(1, 5)):
        de = suyos[-1] if len(suyos) > 1 and ra.random() < .25 else m
        de.n = max(x.n for x in suyos)  # los dos años van en la misma carpeta: que no se repita un número de factura
        que.append(cambia(de, r, p.hasta[de.año]))
    for x in suyos:
        x.guarda()
    que = [x for x in que if x]
    notas.update(f"cambia: {x}" for x in que)
    antes, hoy = p.declaraciones(), p.hoy()

    malas, pagado, hechas = corrige(p, r, hoy, notas)
    for x in malas:
        di(*x)
    quedan = p.por_corregir()
    if any(x["clase"] != "sola" for _, x in quedan):
        return m.clase, mal, notas
    solas = {familia(año, modelo_de(x["que"]) + x["que"][3:]) for año, x in quedan}
    if p.hasta[AÑO] == 4:
        completa(b, AÑO)
        corregido = p.marcas()
        for x in lo_del_año(b, AÑO, del_año, random.Random(f"del año {semilla}"), notas):
            di("lo del año", x)
        if p.marcas() != corregido:
            di("lo del año", "al deshacerlo no vuelve a quedar como se presentó")

    # la misma carpeta, presentada bien a la primera (lo que llegó tarde va aquí en su trimestre, y no se puede comparar)
    if "tarde" not in que:
        shutil.copytree(m.carpeta, carpeta / "otra")
        o = Bandeja(carpeta / "otra")
        o.cierres, o.meses_303, o.otros_presentados = {}, {}, {}
        suyas, buenas = p.declaraciones(), Presentado(o, p.hasta, aparte).declaraciones()
        # con el IVA de 2027 en una declaración, sus pagos a cuenta salen de lo que se declaró de 2026 hasta marzo: lo que se corrige después no los cambia
        fijos = len(suyos) > 1 and suyos[1].anual and not suyos[1].datos["cuota_referencia"] and any(k[0] == AÑO and modelo_de(k[2]) == "303" for k in hechas)
        for k in sorted({*suyas, *buenas}):
            if familia(k[0], k[2]) in solas or fijos and k[0] > AÑO and modelo_de(k[2]) == "303":
                continue
            a, c = suyas.get(k) or {}, buenas.get(k) or {}
            # en los demás, lo que no cambia el resultado no se corrige
            if dif := distintas(cifras(a), cifras(c)) if modelo_de(k[2]) == "303" else distintas({"resultado": resultado(k[2], a)}, {"resultado": resultado(k[2], c)}):
                di("lo que vale", f"{k[2]} del {k[1]}T de {k[0]}, corregido y bien a la primera: {dict(list(dif.items())[:6])}")
        de_menos = neto(buenas)
        for k in sorted({*pagado, *de_menos}):
            dif = round(pagado[k] - de_menos[k], 2)
            if k == "303":  # y lo que queda a compensar
                de_iva = [max((c for c in x.items() if modelo_de(c[0][2]) == "303"), default=((), {}))[1] for x in (suyas, buenas)]
                dif = round(dif - rectificar._pasa(de_iva[0]) + rectificar._pasa(de_iva[1]), 2)
            if abs(dif) > .02 and not (k in solas and dif > 0) and not (fijos and k == "303"):
                di("lo pagado", f"{k}: {pagado[k]:.2f} con las correcciones y {de_menos[k]:.2f} bien a la primera")
        t, año = (hasta + 1, ultimo) if hasta < 4 else (1, ultimo + 1)  # lo que toca presentar después
        # con el SII, el del trimestre es solo una suma: lo que se presenta son los de sus meses
        x, y = ({per: s for per, meses, s in z["meses_303"] if (meses[0] + 2) // 3 == t} if z["meses_303"] else {f"{t}T": z["modelos"][t - 1][0]}
                for z in (cuentas.preparar(z, año, t) for z in (b, o)))
        for per in x:
            if not fijos and (dif := distintas(cifras(x[per]), cifras(y[per]))):
                di("lo siguiente", f"303 de {per} de {año}: {dict(list(dif.items())[:6])}")
        if hoy.year == ultimo and not solas:
            try:
                saldos = [Counter({c: sum(y["deudor"] - y["acreedor"] for y in partidas.sumas_y_saldos(partidas.llevar(z, ultimo)["asientos"]) if y["cuenta"].startswith(c)) for c in DEBE})
                          for z in (b, o)]
                if not igual(*(sum(x.values()) for x in saldos), .02):
                    di("lo que se debe", f"en la contabilidad de {ultimo}, {dict(saldos[0])} corregido y {dict(saldos[1])} bien a la primera")
                notas["contabilidad"] += 1
            except partidas.NoSeLleva:
                pass
        notas["comparado"] += 1
    for año in p.hasta:
        try:
            for x in partidas.llevar(b, año)["comprobaciones"]:
                if not x["cuadra"]:
                    di("contabilidad", f"{año}: {x['que']}: contabilidad {x['contabilidad']}, modelos {x['modelos']}")
        except partidas.NoSeLleva:
            pass
    if p.hasta[AÑO] == 4 and m.clase not in ("sociedad", "atribucion"):  # la renta resta todo lo pagado a cuenta
        notas["renta"] += 1
        if not igual(resta := renta._pagos(cuentas.preparar(b, AÑO, 4))[0], pagado[f"130 de {AÑO}"], .02):
            di("la renta", f"resta {resta} de pagos a cuenta, y se han pagado {pagado[f'130 de {AÑO}']:.2f}")
    # el siguiente se presenta y sigue sin haber nada que corregir
    if hasta < 4 and hechas:
        cierres = p.marcas()
        cuentas.presentar(b, ultimo, hasta + 1)
        if sobra := p.por_corregir("sola"):
            di("el siguiente", f"al presentar el {hasta + 1}T de {ultimo} hay que corregir {[(año, x['t'], x['que'], x['era'], x['es']) for año, x in sobra]}")
        if 4 not in b.cierres[ultimo] or not aparte:
            cuentas.deshacer_presentado(b, ultimo, hasta + 1)
            if p.marcas() != cierres:
                di("el siguiente", "al quitarle la marca, lo de antes no queda como estaba")
    for que_, hacer in {"trimestre": lambda: [cuentas.ver(b, año, t) for año in p.hasta for t in range(1, 5)], "inicio": lambda: resumen.ver(b, hoy),
                        "para decidir": lambda: para_decidir.ver(b, hoy)}.items():
        try:
            json.dumps(hacer(), allow_nan=False)
        except Exception as e:
            di("falla", f"{que_}: {fallo(e)}")
    # y se deshace, de la última a la primera
    if hasta < 3 or not aparte:
        for año, q, que_ in reversed(hechas):
            rectificar.deshacer(b, año, q, que_)
        if p.marcas() != presentado or p.declaraciones() != antes:
            di("deshacer", "no vuelve a quedar como se presentó")
    return m.clase, mal, notas
