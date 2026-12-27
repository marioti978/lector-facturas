"""Quién no presenta el pago a cuenta de la renta (`pagos_130`) y quién no presenta el 303 (todo exento de IVA, o el régimen de la agricultura).
Los años enteros, calculados a mano, en `tests/casos/exento/` y `tests/casos/campo/`. Todo inventado."""
import shutil
from datetime import date

import openpyxl
import pytest

from facturas import pagos_130 as P
from facturas.bandeja import Bandeja
from facturas.cuentas import deshacer_presentado, ficheros, ficheros_anual, guardar, guardar_terceros, preparar, presentar, ver, ver_anual
from facturas.trimestre import calcular
from medicion.casos import _modulo
from test_trimestre import crudo, venta

VACIO = {"ingresos": [], "otros": [], "tratos": {}, "datos": {}}


@pytest.fixture(scope="module")
def moldes(tmp_path_factory):
    d = tmp_path_factory.mktemp("moldes")
    for perfil in ("exento", "campo"):
        _modulo(perfil).crear(d / perfil)
        b = Bandeja(d / perfil)
        guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Alguien", "telefono": "", "contacto": ""})
    return d


@pytest.fixture
def exento(moldes, tmp_path):
    shutil.copytree(moldes / "exento", tmp_path / "exento", copy_function=shutil.copyfile)
    return Bandeja(tmp_path / "exento")


@pytest.fixture
def campo(moldes, tmp_path):
    shutil.copytree(moldes / "campo", tmp_path / "campo", copy_function=shutil.copyfile)
    return Bandeja(tmp_path / "campo")


def datos(epigrafe="", actividad="", **mas):
    return {"epigrafe": epigrafe, "actividad": actividad, "modulos": False, "sociedad": False, "agricola": False} | mas


def nueva(tmp_path, ingresos=(), año=2026, **suyos):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Profesional Inventado", "nif": "00000001R"}
    guardar(b, año, 1, 0, crudo(ingresos, **({"epigrafe": "731"} | suyos)))
    return b


def cambiar(b, año=2026, **suyos):
    h = b.hoja(año)
    b.guardar_hoja(año, h | {"datos": h["datos"] | suyos})


def avisos(b, t, año=2026, gravedad=None):
    return [x for g, x in preparar(b, año, t)["avisos"] if gravedad in (None, g)]


def texto_de(libro):
    return " ".join(str(c.value) for h in openpyxl.load_workbook(libro).worksheets for f in h.iter_rows() for c in f if c.value is not None)


def linea(fecha, base, retencion="", numero="1", tipo="21"):
    return {"fecha": fecha, "numero": numero, "nif": "B00001008", "nombre": "Cliente", "base": str(base), "tipo": tipo, "retencion": str(retencion)}


def test_a_quien_se_le_pregunta():
    """El 70 % con retención libra a profesionales y a las actividades del campo, no a un bar; lo de 2027, a cualquiera que no sea del campo."""
    abogada, bar, campo = datos("731"), datos("673.2"), datos(actividad="B01")
    claves = lambda año, d: [c for c, _ in P.opciones(año, d)]  # noqa: E731
    assert claves(2026, abogada) == ["", "toca", "retencion", "empiezo"] and claves(2026, bar) == [] and claves(2026, campo) == ["", "toca", "retencion", "empiezo"]
    assert claves(2027, abogada) == ["", "toca", "retencion", "empiezo", "exento", "aeat"] and claves(2027, bar) == ["", "exento", "aeat"]
    assert claves(2027, campo) == ["", "toca", "retencion", "empiezo"]
    for otra in ({"sociedad": True}, {"modulos": True}):
        assert claves(2027, abogada | otra) == []
    assert claves(2027, bar | {"atribucion": True}) == []  # en una comunidad de bienes, lo de 2027 es de cada uno
    assert P.agraria(campo) and not P.agraria(abogada) and not P.agraria(datos())
    assert P.agraria(datos(actividad="B05")) and not P.por_retencion(datos(actividad="B05"))  # la pesca va por el 2 %, pero no está en el art. 109


def test_cuanto_lleva_retencion():
    de = lambda x, numero="", nif="", **mas: venta(1, x, **mas) | {"numero": numero, "nif": nif, "fecha": "2026-02-01"}  # noqa: E731
    d = datos("731")
    assert P.con_retencion([], d) is None and P.con_retencion([de(-100)], d) is None
    assert P.con_retencion([de(700, retencion=105), de(300)], d) == 70
    # la retención de una factura con dos tipos de IVA se escribe en una sola línea: cuentan las dos
    assert P.con_retencion([de(100, "A-1", "B1", retencion=15), de(600, "a1", "B1"), de(300, "A-2", "B1")], d) == 70
    # en el régimen de la agricultura, la compensación también es ingreso: 1.120 de 1.620
    con = [de(1000, retencion=22.4) | {"cuota": 120}, de(500) | {"cuota": 0}]
    assert round(P.con_retencion(con, d | {"agricola": True}), 2) == 69.14 and round(P.con_retencion(con, d), 2) == 66.67


def test_lo_que_no_puede_ser_no_cuenta(tmp_path):
    """Una respuesta que no es para ese negocio o ese año da un error y el 130 se sigue presentando."""
    b = nueva(tmp_path, [linea("2026-03-01", 1000)], epigrafe="673.2", pagos_130="retencion")
    e, = [x for x in ver(b, 2026, 1)["errores"] if x["campo"] == "pagos_130"]
    assert "eso es de los profesionales" in e["texto"] and not preparar(b, 2026, 1)["modelos"][0][1].no_toca
    for que, dice in (("exento", "eso empieza en 2027"), ("cualquiera", "esa respuesta no se conoce")):
        cambiar(b, epigrafe="731", pagos_130=que)
        e, = [x for x in ver(b, 2026, 1)["errores"] if x["campo"] == "pagos_130"]
        assert dice in e["texto"] and not preparar(b, 2026, 1)["modelos"][0][1].no_toca
    guardar(b, 2027, 1, 0, crudo(actividad="B01", pagos_130="aeat"))
    e, = [x for x in ver(b, 2027, 1)["errores"] if x["campo"] == "pagos_130"]
    assert "no es para las actividades del campo" in e["texto"]


def test_lo_que_se_paga_sin_los_trimestres_que_no_tocan():
    """El 1T no se presenta: ni lo que habría salido cuenta como pagado (05) ni un negativo suyo se resta después (15)."""
    ventas = [venta(1, 10000), venta(2, 10000)]
    _, con = calcular(2026, 2, ventas, [])
    _, sin = calcular(2026, 2, ventas, [], sin_130={1: "empiezo"})
    # 20.000 − 1.000 de difícil justificación = 19.000 → 3.800; con el 1T pagado (1.900), la mitad
    assert (con[1]["05"], con[1]["19"]) == (1900, 1900) and (sin[1]["05"], sin[1]["19"]) == (0, 3800)
    negativo = calcular(2026, 2, [venta(1, 100, retencion=100), venta(2, 10000)], [], beneficio_anterior=0)
    otro = calcular(2026, 2, [venta(1, 100, retencion=100), venta(2, 10000)], [], beneficio_anterior=0, sin_130={1: "retencion"})
    assert negativo[1][1]["15"] == 100 and otro[1][1]["15"] == 0 and otro[0][1].no_toca == "retencion" and not otro[1][1].no_toca


def test_la_rebaja_de_la_vivienda():
    """Casilla 16: el 2 % de lo ganado en el año (hasta 660,14 € cada trimestre), que en el siguiente no cuenta como pagado; solo si el primer
    trimestre por cuatro no llega a 33.007,20 €."""
    m = calcular(2026, 2, [venta(1, 8000), venta(2, 8000)], [], vivienda=True)
    # 1T: 8.000 − 400 = 7.600 → 1.520 − 152 = 1.368. 2T: 15.200 → 3.040 − 1.368 = 1.672; la rebaja, 304
    assert [(x[1]["05"], x[1]["16"], x[1]["19"]) for x in m] == [(0, 152, 1368), (1368, 304, 1368)]
    assert "16" not in calcular(2026, 1, [venta(1, 8251.80)], [], vivienda=True)[0][1] and "16" in calcular(2026, 1, [venta(1, 8251.79)], [], vivienda=True)[0][1]
    # con lo retenido no queda nada que pagar: tampoco se rebaja
    m = calcular(2026, 1, [venta(1, 8000, retencion=1520)], [], vivienda=True)[0][1]
    assert (m["14"], m["16"], m["19"]) == (0, 0, 0)
    # quien empieza en mayo: lo de su primer trimestre
    assert "16" in calcular(2026, 3, [venta(2, 8000), venta(3, 20000)], [], vivienda=True)[2][1]
    # en el campo, el 2 % de lo cobrado en el trimestre se come todo el pago, hasta 660,14 € en el año
    m = calcular(2026, 4, [venta(1, 8000), venta(2, 12000), venta(3, 12000), venta(4, 12000)], [], agraria=True, vivienda=True)
    assert [x[1]["16"] for x in m] == [160, 240, 240, 20.14] and [x[1]["19"] for x in m] == [0, 0, 0, 219.86]


def test_el_70_por_ciento_del_año_pasado(tmp_path):
    """Con el año anterior hecho aquí se sabe cuánto llevó retención: se dice que el 130 sobra, o que lo que se ha puesto no es así."""
    b = nueva(tmp_path, [linea("2025-03-01", 3000, 450), linea("2025-03-02", 1000, numero="2")], año=2025)
    guardar(b, 2026, 1, 0, crudo([linea("2026-02-01", 1000, 150)], epigrafe="731"))
    # de 2025 no se ha presentado nada con el programa: no se sabe si está todo, y se mira lo de este trimestre
    aviso, = [x for x in avisos(b, 1, gravedad="revisa") if x.startswith("El 130")]
    assert "puede que no haga falta: en este trimestre ha llevado retención el 100 %" in aviso
    for t in (1, 2, 3, 4):
        presentar(b, 2025, t)
    aviso, = [x for x in avisos(b, 1, gravedad="revisa") if x.startswith("El 130")]
    assert "no hace falta: el año pasado llevó retención el 75 %" in aviso
    cambiar(b, pagos_130="retencion")
    assert not [x for x in avisos(b, 1) if x.startswith("El 130")] and preparar(b, 2026, 1)["modelos"][0][1].no_toca == "retencion"
    # y al revés: pone que no toca y no llegó
    h = b.hoja(2025)
    h["ingresos"]["1"][1]["base"] = "1.300"
    b.guardar_hoja(2025, h)
    aviso, = [x for x in avisos(b, 1, gravedad="antes") if x.startswith("El 130")]
    assert "sí toca" in aviso and "fue el 69,7 %" in aviso  # 3.000 de 4.300, sin redondear al 70
    # en el 4.º trimestre, con lo de este año, lo que tocará el que viene
    h["ingresos"]["1"][1]["base"] = "1.000"
    b.guardar_hoja(2025, h)
    aviso, = [x for x in avisos(b, 4, gravedad="ojo") if x.startswith("Este año ha llevado")]
    assert "el 100 % de lo facturado: el año que viene el 130 tampoco toca" in aviso


def test_con_el_justificante_de_otro_programa():
    """De un 4T presentado con otro programa se sabe lo ingresado (01) y lo retenido (06): si al 15 % da el 70 % o más, sobra el 130. Menos
    no dice nada, porque pudo ser el 7 % de quien empieza."""
    hecho = lambda retenido: {4: {"externo": True, "130": {"01": 10000, "06": retenido}}}  # noqa: E731
    assert P.del_año_anterior(datos("731"), [], hecho(1200)) == 80 and P.del_año_anterior(datos("731"), [], hecho(700)) is None
    assert P.del_año_anterior(datos(actividad="B01"), [], hecho(160)) == 80 and P.del_año_anterior(datos("731"), [], {}) is None
    assert P.del_año_anterior(datos("731"), [], hecho(1900)) == 100


def test_lo_presentado_manda(exento):
    """Un trimestre dado por presentado sin su 130 sigue sin él, y uno presentado con él cuenta como pagado, aunque luego se diga otra cosa."""
    b = exento
    presentar(b, 2026, 1)
    c = b.cierres[2026][1]
    assert c["sin_130"] == "empiezo" and not c["130"] and c["beneficio"] == 3012.45
    presentar(b, 2026, 2)
    assert b.cierres[2026][2]["130"]["19"] == 821.98 and "sin_130" not in b.cierres[2026][2]
    cambiar(b, pagos_130="toca")
    p = preparar(b, 2026, 4)
    assert [m[1].no_toca for m in p["modelos"]] == ["empiezo", "", "", ""] and p["modelos"][3][1]["19"] != 960.81  # el 3T ahora sí toca
    aviso, = [x for x in avisos(b, 3, gravedad="antes") if "sin el 130" in x]
    assert aviso.startswith("El 1T se dio por presentado sin el 130") and "fuera de plazo" in aviso
    # quitar la marca, presentarlo y volver a ponerla lo arregla
    for t in (2, 1):
        deshacer_presentado(b, 2026, t)
    presentar(b, 2026, 1)
    assert b.cierres[2026][1]["130"]["19"] > 0 and not [x for x in avisos(b, 3) if "sin el 130" in x]


def test_lo_ganado_sin_el_130_vale_para_el_año_siguiente(exento):
    """La rebaja de la casilla 13 sale de lo ganado el año anterior: también si algún 130 no se presentó."""
    for t in (1, 2, 3, 4):
        presentar(exento, 2026, t)
    p = preparar(exento, 2027, 1)
    assert p["datos"]["beneficio_anterior"] == 17432.16
    # «empecé este año» no pasa al siguiente: hay que volver a mirarlo, y se dice con lo que llevó retención 2026 (16.500 de 25.000)
    assert p["datos"]["pagos_130"] == "" and p["datos"]["sin_303"] and p["datos"]["vivienda"] and not p["modelos"][0][1].no_toca
    cambiar(exento, año=2027, pagos_130="retencion")
    assert any("fue el 66 %" in x for x in avisos(exento, 1, 2027, "antes"))


def test_exento_no_tiene_303_ni_plazos_que_no_son(exento):
    """Ni en los ficheros, ni en «Inicio», ni como vencido, ni en la previsión de tesorería."""
    from facturas import resumen, revision
    from facturas.tesoreria import impuestos

    b = exento
    hechos = {t: {p.name for p in ficheros(b, 2026, t)[1]} for t in (1, 2, 3, 4)}
    assert "2026_2T_130.txt" in hechos[2] and "2026_4T_130.txt" in hechos[4] and "2026_1T_115.txt" in hechos[1]
    assert not any("_130" in x for x in hechos[1] | hechos[3]) and not any("_303" in x or "_390" in x for h in hechos.values() for x in h)
    assert resumen.que_toca(b, 2026, 1)["modelos"] == ["115"] and resumen.que_toca(b, 2026, 2)["modelos"] == ["130", "115"]
    r = resumen.ver(b, hoy=date(2026, 4, 2))
    assert [(p["año"], p["t"], p["modelos"]) for p in r["plazos"] if p.get("t")] == [(2026, 1, ["115"])]
    assert [(x["año"], x["t"]) for x in revision.vencidos(b, date(2026, 5, 4))] == [(2026, 1)]  # por el 115
    textos = {x["texto"]: x["importe"] for x in impuestos(b, date(2026, 7, 1), date(2027, 3, 1), date(2027, 1, 5))[0]}
    assert not any("303" in x or "390" in x for x in textos) and textos["Modelo 130 del 4T de 2026"] == 960.81
    assert "Modelo 130 del 3T de 2026" not in textos and "Modelo 130 del 1T de 2026" not in textos


def test_un_trimestre_sin_nada_que_presentar(tmp_path):
    """Todo exento, con retención lo que cobra y sin alquiler ni sueldos: ese trimestre no es un plazo ni está vencido."""
    from facturas import resumen, revision

    b = nueva(tmp_path, [linea("2026-03-01", 1000, 70, tipo="0")], epigrafe="836", regimen_iva="exento", pagos_130="empiezo")
    assert resumen.que_toca(b, 2026, 1)["modelos"] == [] and not revision.vencidos(b, date(2026, 5, 4))
    assert not [p for p in resumen.ver(b, hoy=date(2026, 4, 2))["plazos"] if p.get("t") == 1]
    cambiar(b, pagos_130="toca")
    assert resumen.que_toca(b, 2026, 1)["modelos"] == ["130"] and len(revision.vencidos(b, date(2026, 5, 4))) == 1


def test_la_contabilidad_de_quien_no_presenta_el_303(exento):
    """Lo que compra en otro país de la UE lo declara con el 309: la contabilidad decía que no cuadraba con un 303 que no existe."""
    from facturas.partidas import llevar

    b, d = exento, {"emisor": "Software Imaginario Ltd", "nif_emisor": "IE1234567T", "numero_factura": "S-1", "fecha": "2026-02-03",
                    "iva": [{"tipo": 0, "base": 100, "cuota": 0}], "recargo": 0, "retencion": 0, "total": 100}
    (b.carpeta / "s1.pdf").write_bytes(b"%PDF s1")
    b.guardar("s1", b.carpeta / "s1.pdf", "", {"leido": d, "visto": True, "coste": 0})
    b.decidir("s1", "aprobada", d)
    r = llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), [c for c in r["comprobaciones"] if not c["cuadra"]]
    suya = [c for c in r["comprobaciones"] if "309" in c["que"]]
    assert [(c["que"], c["contabilidad"]) for c in suya] == [("IVA del 1T que no va en un 303, sino en el 309", 21)] and not any("casilla 46" in c["que"] for c in r["comprobaciones"])
    assert [a["origen"] for a in r["asientos"] if a["concepto"] == "Liquidación del IVA del 1T"] == ["Modelo 309 del 1T"]


def test_exento_en_el_año_y_en_la_pantalla(exento):
    v = ver(exento, 2026, 1)
    assert [m["nombre"] for m in v["modelos"]] == ["130", "115"] and v["modelos"][0]["no_toca"].startswith("No hay que presentarlo este trimestre")
    assert "llevas ganado 3.012,45 €" in v["modelos"][0]["frase"] and "a ti no te toca hacerlo" in v["modelos"][0]["frase"]
    assert [c for c, _ in v["opciones_130"]] == ["", "toca", "retencion", "empiezo"] and v["datos"]["vivienda"] == "si"
    a = ver_anual(exento, 2026)
    assert a["sin390"].startswith("Todo lo que haces está exento de IVA: no se presenta el 390") and a["sin390_llano"]
    a, libro = ficheros_anual(exento, 2026)
    assert a["fichero_390"] is None and any("390" in x for x in a["problemas_aeat"]) and "Modelo 390" not in texto_de(libro)
    # el resumen del trimestre no enseña un 303 que no se presenta, y dice por qué no toca el 130 o cuánto baja por la vivienda
    primero, segundo = (texto_de(ficheros(exento, 2026, t)[1][0]) for t in (1, 2))
    assert "303 (" not in primero + segundo and "no hay que presentarlo; esto es lo ganado en el año" in primero and "vivienda habitual" in segundo


def test_exento_con_ventas_que_no_lo_son(exento):
    """Con una venta con IVA o a otro país sí hay 303: se avisa, y no se presenta nada por su cuenta."""
    h = exento.hoja(2026)
    fila = dict.fromkeys(("numero", "hasta", "nif", "nombre", "cuota", "retencion"), "") | {"fecha": "2026-03-02", "base": "100", "tipo": "21"}
    h["ingresos"]["1"].append(fila)
    exento.guardar_hoja(2026, h)
    assert any("Hay ventas con IVA (100,00 € de base)" in x for x in avisos(exento, 1, gravedad="antes"))
    # sin escribir el tipo, está exenta: no hay que poner el 0
    h = exento.hoja(2026)
    h["ingresos"]["1"][-1]["tipo"] = ""
    exento.guardar_hoja(2026, h)
    p = preparar(exento, 2026, 1)
    assert not p["errores"] and not any("Hay ventas con IVA" in x for x in avisos(exento, 1)) and p["modelos"][0][1]["01"] == 4600


def test_el_130_del_campo_en_su_fichero(campo):
    """El apartado II (08 a 11) y nada en el I; sin 303, 390 ni libro que los nombre."""
    from facturas import ficheros_aeat as F

    hechos, problemas = F.hacer(campo, 2026, 3)
    assert set(hechos) == {"130"} and not problemas
    _, casillas = F.leer(hechos["130"], "130", 2026)
    assert not any(casillas.get(f"0{n}") for n in range(1, 8))
    assert (casillas["08"], casillas["09"], casillas["10"], casillas["11"], casillas["19"]) == (20300, 406, 336, 70, 70)
    assert ficheros_anual(campo, 2026)[0]["fichero_390"] is None and not (campo.carpeta / "trimestres" / "2026_0A_390.txt").exists()


def test_una_actividad_del_campo_en_el_regimen_general(campo):
    """Quien renunció al régimen de la agricultura presenta su 303; se pregunta, porque lo normal es lo otro. Su 130 sigue siendo el 2 %."""
    cambiar(campo, regimen_iva="")
    h = campo.hoja(2026)
    for lineas in h["ingresos"].values():
        for x in lineas:
            x["tipo"], x["cuota"] = "4", ""
    campo.guardar_hoja(2026, h)
    p = preparar(campo, 2026, 1)
    assert any("va normalmente en su régimen especial" in x for x in avisos(campo, 1, gravedad="revisa"))
    iva, irpf = p["modelos"][0]
    assert iva["27"] == 120 and irpf["08"] == 3000 and irpf["09"] == 60  # el IVA que cobra ya no es ingreso


def test_la_compensacion_y_sus_tipos(campo):
    """En el régimen de la agricultura valen el 12, el 10,5 y el 0: con otro, la línea no cuenta y se dice."""
    h = campo.hoja(2026)
    h["ingresos"]["1"][0]["tipo"], h["ingresos"]["1"][0]["cuota"] = "10,5", ""
    campo.guardar_hoja(2026, h)
    p = preparar(campo, 2026, 1)
    assert not p["errores"] and p["modelos"][0][1]["08"] == 3315
    h["ingresos"]["1"][0]["tipo"] = "21"
    campo.guardar_hoja(2026, h)
    assert [e["campo"] for e in preparar(campo, 2026, 1)["errores"]] == ["tipo"]


def test_quien_lo_tiene_con_hacienda(tmp_path):
    """Desde 2027, «lo calcula Hacienda»: no se presenta, y en la renta cuenta lo que se escribe que ha cobrado."""
    b = nueva(tmp_path, [linea("2027-02-01", 10000, 1500)], año=2027, pagos_130="aeat", cifra_negocios="40000")
    v = ver(b, 2027, 1)
    m = next(x for x in v["modelos"] if x["nombre"] == "130")
    assert "lo calcula Hacienda" in m["no_toca"] and not any("_130" in p.name for p in ficheros(b, 2027, 1)[1])
    assert not preparar(b, 2027, 1)["errores"]


def test_lo_que_cobra_hacienda_cuenta_en_la_renta(exento):
    """Con «lo calcula Hacienda» no hay 130 de donde sacarlo: lo que ha cobrado se escribe en «Renta» y se resta como los demás (0604)."""
    from facturas.renta import calcular as renta

    h = exento.hoja(2026)
    exento.guardar_hoja(2026, h | {"renta": h["renta"] | {"pagos_hacienda": "1.234,56"}})
    assert renta(exento, 2026)["cuota"]["0604"] == round(821.98 + 960.81 + 1234.56, 2)
