"""El modelo 309: el IVA de lo que compra sin él quien no presenta el 303 (recargo de equivalencia, exentos y agricultores). Datos inventados."""
from datetime import date

import pytest
from test_pantalla import meter

from facturas import ficheros_aeat as F
from facturas import niveles, no_periodica, partidas, pasos, resumen, tesoreria
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, ficheros, guardar, guardar_terceros, preparar, presentar, ver

TELAS, NUBE, CHATARRA, LIBROS = "IT00001230895", "US-123456", "B12345674", "FR05987654321"
CUENTA = "ES9121000418450200051332"
TRATO = {"iva": "", "gasto": "", "base": ""}
TRATOS = {TELAS: {**TRATO, "concepto": "G01"}, "US123456": {**TRATO, "concepto": "G22", "pais": "US"}, CHATARRA: {**TRATO, "concepto": "G01", "isp": "21"},
          LIBROS: {**TRATO, "concepto": "G01", "isp": "4"}}


def entra(b, numero, nif, fecha, base, cuota=0, tipo=0):
    d = {"emisor": "Proveedor Inventado", "nif_emisor": nif, "numero_factura": numero, "fecha": fecha, "iva": [{"tipo": tipo, "base": base, "cuota": cuota}],
         "recargo": 0, "retencion": 0, "total": round(base + cuota, 2)}
    clave = meter(b, numero, d)
    b.decidir(clave, "aprobada", d)
    return clave


def llevar(b, año=2026, t=1, ingresos=(), **datos):
    guardar(b, año, t, b.hoja(año)["version"], {"ingresos": list(ingresos), "otros": [], "tratos": TRATOS, "datos": {"beneficio_anterior": "20000"} | datos})


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Tienda Inventada", "nif": "00000001R"}
    guardar_terceros(b, b.terceros.get("version", 0), {}, {"nombre": "Inventada Tienda, Rosa"})
    return b


def los_309(b, t, año=2026):
    return {m.hecho: dict(m) for m in preparar(b, año, t)["m309"]}


def avisos(b, t, que="309", año=2026):
    dichos = [(g, x) for g, x in preparar(b, año, t)["avisos"] if que in x]
    assert all(niveles.aviso(x) != x for _, x in dichos), dichos  # en los niveles llanos, sin jerga
    return dichos


def test_en_recargo_cada_clase_de_compra_en_su_declaracion(b):
    """La mercancía de la UE lleva IVA y recargo; el servicio de fuera, solo IVA. Son dos hechos imponibles, y el impreso no admite más que uno."""
    llevar(b, regimen_iva="recargo")
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    entra(b, "L-1", LIBROS, "2026-02-11", 200)  # a este proveedor se le ha dicho el 4 %
    entra(b, "N-1", NUBE, "2026-03-05", 50)
    assert los_309(b, 1) == {"ue": {"07": 1000, "09": 210, "16": 1000, "18": 52, "01": 200, "03": 8, "10": 200, "12": 1, "22": 271, "24": 271},
                             "isp": {"07": 50, "09": 10.5, "22": 10.5, "24": 10.5}}
    (g, x), = avisos(b, 1)
    assert g == "revisa" and "Son 281,50 € (con el recargo de equivalencia" in x and "Son dos declaraciones (compras de bienes a otros países de la UE, 271,00 €" in x
    v = ver(b, 2026, 1)
    assert [(m["nombre"], m.get("orden"), m["resultado"], m["llano"]) for m in v["modelos"]][:2] == [("309", 0, 271, niveles.MODELOS["309"]), ("309", 1, 10.5, niveles.MODELOS["309"])]
    assert "con el recargo de equivalencia" in v["modelos"][0]["frase"] and "recargo" not in v["modelos"][1]["frase"]
    # y su gasto lleva el IVA y el recargo: es lo que ha costado
    assert sum(x["gasto"] for x in preparar(b, 2026, 1)["gastos"] if x.get("clave")) == 1000 + 210 + 52 + 200 + 8 + 1 + 50 + 10.5
    assert los_309(b, 2) == {} and avisos(b, 2) == []  # solo en el trimestre en que se compra


def test_su_fichero_se_lee_igual(b):
    llevar(b, regimen_iva="recargo")
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    entra(b, "N-1", NUBE, "2026-03-05", 50)
    hechos, _ = F.hacer(b, 2026, 1, {"domiciliar": True, "iban": CUENTA})
    campos, casillas = F.leer(hechos["309:ue"], "309", 2026)
    suyos = {n: v.strip() for (_, n), v in campos.items()}
    assert (suyos[6], suyos[7], suyos[8], suyos[9], suyos[10], suyos[11]) == ("U", "00000001R", "INVENTADA TIENDA", "ROSA", "2026", "1T")
    assert (suyos[16], suyos[17], suyos[61]) == ("2", "1", CUENTA)  # recargo de equivalencia; adquisición intracomunitaria
    assert {k: v for k, v in casillas.items() if v} == {"07": 1000, "08": 21, "09": 210, "16": 1000, "17": 5.2, "18": 52, "22": 262, "24": 262}
    campos, casillas = F.leer(F.hacer(b, 2026, 1)[0]["309:isp"], "309", 2026)
    suyos = {n: v.strip() for (_, n), v in campos.items()}
    assert (suyos[6], suyos[16], suyos[17], suyos[61], casillas["24"]) == ("I", "2", "3", "", 10.5)
    ficheros(b, 2026, 1), F.escribir(b, 2026, 1)
    assert {x.name for x in (b.carpeta / "trimestres").glob("*309*")} == {"2026_1T_309_ue.txt", "2026_1T_309_isp.txt"}
    # si ya no toca, su fichero se quita: no queda uno viejo que presentar
    llevar(b, regimen_iva="")
    F.escribir(b, 2026, 1)
    assert not list((b.carpeta / "trimestres").glob("*309*"))


@pytest.mark.parametrize("regimen, situacion", [("exento", "3"), ("agricola", "1")])
def test_exentos_y_agricultores(b, regimen, situacion):
    """Sin recargo; los bienes de la UE no se declaran aquí hasta los 10.000 € al año, salvo que se elija (art. 14 de la Ley del IVA)."""
    llevar(b, regimen_iva=regimen)
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    assert los_309(b, 1) == {"ue": {"07": 1000, "09": 210, "22": 210, "24": 210}} and preparar(b, 2026, 1)["m309"][0].situacion == situacion
    assert [g for g, _ in avisos(b, 1)] == ["revisa", "ojo"] and avisos(b, 1, "10.000 €")[0][0] == "ojo"
    entra(b, "T-2", TELAS, "2026-05-10", 9500)
    assert avisos(b, 2, "10.000 €") == []  # ya se han pasado: toca declararlas, y no hay nada que elegir


def test_pasados_los_diez_mil_el_proveedor_no_cobra_el_iva_de_su_pais(b):
    llevar(b, regimen_iva="exento")
    entra(b, "T-1", TELAS, "2026-02-10", 6000, tipo=22, cuota=1320)
    assert los_309(b, 1) == {} and avisos(b, 1, "10.000 €") == []
    entra(b, "T-2", TELAS, "2026-05-10", 5000, tipo=22, cuota=1100)
    assert los_309(b, 2) == {} and [g for g, _ in avisos(b, 2, "10.000 €")] == ["revisa"]


def test_quien_presenta_el_303_no_lo_presenta(b):
    llevar(b)
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    assert los_309(b, 1) == {} and avisos(b, 1) == [] and preparar(b, 2026, 1)["modelos"][0][0]["10"] == 1000


def test_lo_comprado_y_lo_devuelto(b):
    """En el mismo trimestre se quitan entre sí; en otro, saldría negativo: no se presenta, y un aviso lo dice."""
    llevar(b, regimen_iva="recargo")
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    entra(b, "T-2", TELAS, "2026-03-10", -400)
    assert los_309(b, 1)["ue"]["24"] == 157.2
    entra(b, "T-3", TELAS, "2026-04-10", -100)
    (g, x), = avisos(b, 2)
    assert g == "antes" and "sale a -26,20 € por un abono" in x and los_309(b, 2)["ue"]["24"] == -26.2
    hechos, problemas = F.hacer(b, 2026, 2)
    assert "309:ue" not in hechos and any("309 de compras de bienes" in x and "no sale a pagar" in x for x in problemas)
    assert "309" not in resumen.que_toca(b, 2026, 2)["modelos"]
    entra(b, "T-4", TELAS, "2026-05-10", 100)
    assert los_309(b, 2) == {}  # comprado y devuelto entero: nada que declarar


def test_lo_que_llega_con_su_trimestre_presentado_va_en_otro_309_de_aquel(b):
    llevar(b, regimen_iva="recargo")
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    presentar(b, 2026, 1)
    assert b.cierres[2026][1]["309"] == {"ue": {"07": 1000, "09": 210, "16": 1000, "18": 52, "22": 262, "24": 262}}
    entra(b, "T-2", TELAS, "2026-03-20", 500)
    entra(b, "T-3", TELAS, "2026-04-20", 100)
    assert los_309(b, 1)["ue"]["24"] == 262 and los_309(b, 2)["ue"]["24"] == 26.2  # la de marzo no se cuela en el segundo
    assert [(g, "Compras del 1T" in x and "131,00 €" in x) for g, x in avisos(b, 2)] == [("antes", True), ("revisa", False)]
    assert avisos(b, 1, "ya se presentó") == []


def test_lo_de_un_trimestre_presentado_con_otro_programa_no_se_prepara_aqui(b):
    """No se sabe si ya iba en el 309 de entonces, y lo de otro programa no se corrige aquí: el aviso mandaba a «Corregir lo presentado», donde no hay nada."""
    llevar(b, regimen_iva="recargo")
    b.cierres = {2026: {1: {"facturas": [], "303": {}, "130": {}, "externo": True}}}
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    h = b.hoja(2026)
    guardar(b, 2026, 2, h["version"], {"ingresos": [], "otros": [], "tratos": TRATOS, "datos": h["datos"], "tardias": {f["id"]: "si" for f in b.todas()}})
    (g, x), = avisos(b, 2)
    assert g == "antes" and x.startswith("Compras del 1T, que ya está presentado, en las que el IVA lo declaras tú") and "Corregir lo presentado" not in x
    assert "Ese trimestre se presentó con otro programa y no se sabe si ya iban en él" in x and "262,00 €" in x


def test_si_cambia_despues_de_presentado_se_avisa(b):
    llevar(b, regimen_iva="recargo")
    entra(b, "T-1", TELAS, "2026-02-10", 1000)
    presentar(b, 2026, 1)
    guardar(b, 2026, 1, b.hoja(2026)["version"], {"ingresos": [], "otros": [], "tratos": TRATOS | {TELAS: {**TRATO, "concepto": "G01", "isp": "10"}},
                                                  "datos": {"beneficio_anterior": "20000", "regimen_iva": "recargo"}})
    (g, x), = avisos(b, 1, "ya se presentó")
    assert g == "antes" and x.startswith("El 309 del 1.º trimestre (compras de bienes a otros países de la UE) ya se presentó y ahora sale distinto: 262,00 € presentado, "
                                         "114,00 € ahora.") and "se pide a Hacienda que lo rectifique" in x


def test_en_los_plazos_y_en_la_tesoreria(b):
    llevar(b, t=2, regimen_iva="recargo", ingresos=[{"fecha": "2026-04-30", "base": "3000", "tipo": "21"}])
    entra(b, "T-1", TELAS, "2026-05-10", 1000)
    entra(b, "N-1", NUBE, "2026-06-05", 50)
    hoy = date(2026, 7, 2)
    fila = next(x for x in resumen.ver(b, hoy)["plazos"] if (x["año"], x["t"]) == (2026, 2))
    assert fila["modelos"][0] == "309" and dict(fila["importes"])["309"] == 272.5 and fila["declaraciones_309"] == 2
    assert (fila["fecha"], fila["domiciliar"]) == ("2026-07-20", "2026-07-15")
    assert next(x["importe"] for x in tesoreria.impuestos(b, hoy, date(2026, 8, 1), hoy)[0] if "309" in x["texto"]) == 272.5
    # con el trimestre a medias no se estira con los días: es lo comprado
    a_medias = date(2026, 6, 10)
    assert [x["importe"] for x in tesoreria.impuestos(b, a_medias, date(2026, 8, 1), a_medias)[0] if "309" in x["texto"]] == [272.5]
    assert "309" in str(pasos.ver(b, hoy))
    assert "309" not in resumen.que_toca(b, 2026, 3)["modelos"]


def test_la_contabilidad_de_quien_esta_exento_la_debe(b):
    llevar(b, regimen_iva="exento", epigrafe="832")
    entra(b, "N-1", NUBE, "2026-03-05", 50)
    r = partidas.llevar(b, 2026)
    suya, = [c for c in r["comprobaciones"] if "309" in c["que"]]
    assert suya["contabilidad"] == los_309(b, 1)["isp"]["24"] == 10.5


def test_lo_de_aqui_con_inversion_del_sujeto_pasivo(b):
    """Móviles, chatarra… es «isp», y en recargo también lleva el recargo si es para revender (art. 156.3.º de la Ley del IVA)."""
    llevar(b, regimen_iva="recargo")
    entra(b, "C-1", CHATARRA, "2026-02-10", 100)
    assert los_309(b, 1) == {"isp": {"07": 100, "09": 21, "16": 100, "18": 5.2, "22": 26.2, "24": 26.2}}


def test_la_que_llega_con_su_año_presentado(b):
    """No va en ningún 303, que no se presentaba: va en un 309 de su trimestre, y se puede decir que ya está."""
    llevar(b, regimen_iva="recargo")
    for t in (1, 2, 3, 4):
        presentar(b, 2026, t)
    clave = entra(b, "T-1", TELAS, "2026-11-10", 1000)
    (g, x), = avisos(b, 1, "ya presentado", 2027)
    assert g == "ojo" and "Su IVA, 262,00 €, va en un modelo 309 del trimestre de cada una" in x and "303" not in x  # lo que hay que presentar lo dice su trimestre
    v = ver(b, 2027, 1)["tardias"]
    assert v[0]["opciones"] == [("", "Falta declararla en un 309 de su trimestre"), ("no", "Ya está declarada")]
    suyo, = [x for x in anual(b, 2026)["avisos"] if "ya presentados" in x]
    assert "va en un modelo 309 de su trimestre: el 1T de 2027 dice cómo" in suyo and "303" not in suyo
    guardar(b, 2027, 1, b.hoja(2027)["version"], {"ingresos": [], "otros": [], "tratos": TRATOS, "datos": {"regimen_iva": "recargo"}, "tardias": {clave: "no"}})
    assert avisos(b, 1, "ya presentado", 2027) == []


def test_un_abono_no_resta_de_la_otra_declaracion():
    assert no_periodica.a_pagar([{"24": 100}, {"24": -30}]) == 100 and no_periodica.a_pagar([]) == 0
