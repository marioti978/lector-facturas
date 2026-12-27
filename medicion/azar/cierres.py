"""Negocios que cierran a mitad de año (`inicio`): de lo que pasó hasta ese día no se queda nada sin declarar, y de después no se pide nada que no lleve algo. Lo que se ha dejado de declarar al
cerrar no lo ve ninguna suma: los trimestres que se piden cuadran entre ellos, y lo que falta es justo lo que el programa dice que no hay que presentar."""

import random
from datetime import date

from .mundo import AÑO, CUENTA, TARDE, Mundo
from .negocios import Visto, _comprobar, igual, los_textos_son_para_una_persona, nada_se_rompe

CIERRES = {}


def de_cierre(f):
    CIERRES[f.__name__] = f
    return f


class Cierra(Mundo):
    """El mismo negocio que daría esa semilla, que cierra algún día de uno de sus trimestres (con su propio azar). De después, si acaso, llega alguna compra."""

    def _empieza(self):
        super()._empieza()
        self.rz = random.Random(f"cierre {self.semilla}")
        self.ultimo = self.rz.randrange(self.primero, 5)
        self.cese = max(f"{self.año}-{3 * self.ultimo - self.rz.randrange(3):02d}-{self.rz.randrange(10, 29)}", self.datos.get("inicio", ""))
        if self.clase.startswith("modulos"):
            self.modulos["baja"] = self.cese
            if self.modulos.get("alta", "") > self.cese:  # si no, es que cerró y ha vuelto a abrir
                del self.modulos["alta"]
            if self.modulos.get("temporada"):  # y de temporada, después no abre ningún día
                self.modulos |= {f"dias{t}": "0" for t in range(self.ultimo + 1, 5)}
                self.modulos["temporada"] = str(sum(int(self.modulos[f"dias{t}"]) for t in range(1, 5)) or 60)
        else:
            self.datos["cese"] = self.cese
        if self.rz.random() < .3:
            self.datos["devolucion"] = CUENTA

    def crear(self, presenta=None):
        from facturas.cuentas import presentar

        r, luego = self.rz, self.rz.random() < .3
        self.presenta = r.randrange(5)
        self.guarda()
        for t in range(self.primero, 5):
            if t <= self.ultimo:
                for hacer, veces in ((self.compra, r.randrange(1, 7)), (self.venta, r.randrange(1, 6)), (self.gasto, r.randrange(4)), (self.importacion, r.random() < .2), (self.bien_viejo, r.random() < .4)):
                    for _ in range(veces):
                        hacer(t)
            elif luego and r.random() < .5:
                self.compra(t, r.choice(["gasto", "exento", "profesional"]))
            self.guarda()
            if t <= min(self.presenta, self.ultimo):
                presentar(self.b, self.año, t)
                if r.random() < .4:  # una que llega tarde
                    self.compra(r.randrange(self.primero, t + 1), r.choice(TARDE))
                    self.guarda()
        return self


def pedidos(m, v):
    """[(trimestre, mes o «»)] de los 303 de después de cerrar que se piden, y los que no: [(si se pide, casillas)]."""
    from facturas.inicio import cerrado, mes_fuera

    if v.p["meses_303"]:
        return [(not mes_fuera(m.año, de, v.p) if not per.endswith("T") else not cerrado(m.año, int(per[0]), v.p), x) for per, de, x in v.p["meses_303"] if date(m.año, de[-1], 1) > v.d["cese"]]
    return [(not cerrado(m.año, t, v.p), v.modelos[t - 1][0]) for t in range(m.ultimo + 1, 5) if t not in v.p["hecho"]]


@de_cierre
def no_se_deja_nada_sin_declarar(m, v):
    """El IVA de los 303 que no se piden es cero, y lo que quede a favor al acabar el año está en uno que sí se pide (o avisa de que hace falta la cuenta)."""
    if v.d["sin_303"] or v.d["anual"]:
        return
    suyos = pedidos(m, v)
    k = "58" if v.d["simplificado"] else "46"
    if mal := [x[k] for pide, x in suyos if not pide and not igual(x.get(k), 0)]:
        yield f"de los que no se piden: {mal}"
    if suyos and (x := suyos[-1][1]).get("110", 0) > .01 and not suyos[-1][0]:
        yield f"quedan {x['110']} a favor y el último del año no se pide"


@de_cierre
def despues_solo_se_pide_lo_que_lleva_algo(m, v):
    """De los trimestres de después, también los del año siguiente: ni pagos a cuenta sin ventas, ni retenciones sin nadie a quien retener, ni un 303 vacío que no sea el último del año."""
    from facturas import cuentas, resumen
    from facturas.trimestre import AÑOS

    for x in resumen.proximos(m.b, date(m.año, 3 * m.ultimo, 28), date(m.año + 1, 12, 31)):
        if not x["t"] or (x["año"], x["t"]) <= (m.año, m.ultimo) or x["año"] not in AÑOS:
            continue
        p = cuentas.mirar(m.b, x["año"], x["t"])
        ventas = any(y["t"] == x["t"] and not y.get("vendido") for y in p["ingresos"])
        retiene = {n[:3] for n, *_ in p["retenciones"]}
        if sobran := [n for n in x["modelos"] if n in ("130", "131") and not ventas or n in ("111", "115") and n not in retiene]:
            yield f"{x['año']} {x['t']}T: se piden {sobran}"
        c = next((y for per, _, y in p["meses_303"] or () if x.get("mes") == resumen_mes(per)), None) or p["modelos"][x["t"] - 1][0]
        if "303" in x["modelos"] and not any(c.lineas.values()) and not (x["t"] == 4 and (c.get("110") or p["datos"]["simplificado"] or p["datos"]["anual"])):
            yield f"{x['año']} {x['t']}T {x.get('mes', '')}: se pide un 303 vacío"


def resumen_mes(per):
    from facturas.trimestre import nombre_periodo

    return "" if per.endswith("T") else nombre_periodo(per)


@de_cierre
def lo_que_no_se_ha_dado_de_baja_no_se_sigue_amortizando(m, v):
    from facturas import cuentas
    from facturas.bienes import fin_trimestre
    from facturas.trimestre import AÑOS

    sin_baja = {x.get("id") for x in m.b.bienes["lista"] if not x.get("baja")}
    if v.d["sociedad"]:
        return
    del_siguiente = cuentas.preparar(m.b, m.año + 1, 4)["gastos"] if m.año + 1 in AÑOS else []
    fin = fin_trimestre(m.año, m.ultimo).isoformat()
    if mal := [(x["fecha"], x["gasto"]) for x in v.p["gastos"] + v.p["tardios"] + del_siguiente if x.get("bien") in sin_baja and x["fecha"] > fin and not x.get("tarde")]:
        yield f"cerró el {m.cese}: {mal}"


@de_cierre
def presentado_lo_que_se_pide_no_queda_nada(m, v):
    """Marcando cada trimestre que se pide, en febrero no hay nada vencido sin marcar, salvo lo que tiene su propia marca."""
    from facturas import cuentas, inicio, revision

    for t in range(m.primero, 5):
        p = cuentas.preparar(m.b, m.año, t)
        if t not in p["hecho"] and not inicio.nada_que_presentar(m.año, t, p):
            cuentas.presentar(m.b, m.año, t)
    if quedan := [x["texto"][:90] for x in revision.vencidos(m.b, date(m.año + 1, 2, 20)) if x.get("entero") or " 303 de" in x["texto"]]:
        yield f"siguen vencidos: {quedan}"
    if mal := [x["modelo"] for x in cuentas.preparar(m.b, m.año, 4)["por_corregir"] if x["t"] > m.ultimo]:
        yield f"hay que corregir lo recién presentado: {mal}"


def revisar(semilla, carpeta, solo=(), clase=None, año=AÑO):
    m = Cierra(semilla, carpeta / "carpeta", año, clase=clase).crear().declara()
    m.notas[f"cierra en el {m.ultimo}T"] += 1
    return m.clase, _comprobar({f.__name__: f for f in (nada_se_rompe, los_textos_son_para_una_persona)} | CIERRES, solo, m, Visto(m)), m.notas
