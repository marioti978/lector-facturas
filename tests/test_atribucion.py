"""Comunidades de bienes y demás entidades en atribución de rentas (`atribucion`): el reparto, el 130 de cada uno, el 184 y sus avisos. El
año entero de una, calculado a mano, en `tests/casos/comunidad/`. Todo inventado."""
import shutil
from datetime import date

import openpyxl
import pytest

from facturas import atribucion as A
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, deshacer_presentado, fichero_informativa, ficheros, ficheros_anual, guardar, preparar, presentar, ver
from medicion.casos import _modulo

ANA, LUIS, MARTA = "00000160E", "00000161T", "00000162R"
VENTA = {"fecha": "2026-03-31", "numero": "V1", "base": "10000", "tipo": "21"}


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    d = tmp_path_factory.mktemp("comunidad") / "taller"
    _modulo("comunidad").crear(d)
    return d


@pytest.fixture
def b(molde, tmp_path):
    shutil.copytree(molde, tmp_path / "taller", copy_function=shutil.copyfile)
    return Bandeja(tmp_path / "taller")


def dos(*filas, año=2026):
    """Quienes la forman, de [(nif, parte, desde, hasta)]."""
    claves = ("nif", "parte", "desde", "hasta")
    return A.leer([dict(zip(claves, (*f, "", "", "")[:4])) | {"nombre": f"Inventado, {i}"} for i, f in enumerate(filas, 1)], año)


def nueva(tmp_path, nif="E00001602", filas=({"nif": ANA, "nombre": "Uno, Ana", "parte": "50"}, {"nif": LUIS, "nombre": "Dos, Luis", "parte": "50"}), otros=(), ingresos=(VENTA,), **datos):
    (tmp_path / "otra").mkdir()
    b = Bandeja(tmp_path / "otra")
    b.negocio = {"nombre": "Otra CB", "nif": nif}
    guardar(b, 2026, 1, 0, {"ingresos": list(ingresos), "otros": list(otros), "tratos": {}, "datos": {"epigrafe": "691.2", "forma": "atribucion"} | datos, "participes": list(filas)})
    return b


def avisos(b, t=1, gravedad=None):
    return [x for g, x in preparar(b, 2026, t)["avisos"] if gravedad in (None, g)]


def test_se_reparte_al_centimo_y_por_fechas():
    tres, _ = dos((ANA, "33,33"), (LUIS, "33,33 %"), (MARTA, "33,34"))
    assert A.repartir(tres, [("2026-01-01", 100)]) == [33.33, 33.33, 33.34]
    iguales, errores = dos((ANA,), (LUIS,), (MARTA,))
    assert not errores and iguales[0]["iguales"]
    for n in (100, 0.01, 0.02, -100, 1234.57):  # ni sobra ni falta un céntimo
        assert round(sum(A.repartir(iguales, [("2026-05-05", n)])), 2) == n
    tercios, _ = dos((ANA, "1/3"), (LUIS, "2/3"))
    assert A.repartir(tercios, [("2026-01-01", 300)]) == [100, 200]
    # tres veces 33,3: suma 99,9 por el redondeo, y se reparte todo
    assert sum(A.repartir(dos((ANA, "33,3"), (LUIS, "33,3"), (MARTA, "33,3"))[0], [("2026-01-01", 1000)])) == 1000
    # Marta entra el 1 de julio con la mitad de lo de Luis: lo de antes no le toca
    entra, errores = dos((ANA, "50"), (LUIS, "50", "", "2026-06-30"), (LUIS, "25", "2026-07-01"), (MARTA, "25", "2026-07-01"))
    assert not errores and [x["nif"] for x in entra] == [ANA, LUIS, MARTA]
    assert A.repartir(entra, [("2026-06-30", 100), ("2026-07-01", 100)]) == [100, 75, 25]
    assert A.cambios(entra, 2026) == ["2026-01-01", "2026-07-01"] and A.fija(entra, 0, 2026) == 0.5 and A.fija(entra, 1, 2026) is None


@pytest.mark.parametrize("fila, campo, dicho", [
    (("", "50"), "nif", "falta su NIF"), (("00000160A", "50"), "nif", "no es válido"), (("FR12345678901", "50"), "nif", "su NIF español"),
    ((ANA, ""), "parte", "falta su parte"), ((ANA, "150"), "parte", "de 0 a 100"), ((ANA, "mucho"), "parte", "de 0 a 100"), ((ANA, "1/0"), "parte", "de 0 a 100"),
    ((ANA, "50", "2025-03-01"), "desde", "un día de 2026"), ((ANA, "50", "2026-06-01", "2026-03-01"), "hasta", "antes de que entrara")])
def test_lo_mal_escrito_se_dice_en_su_casilla(fila, campo, dicho):
    _, errores = dos((LUIS, "50"), fila)
    assert [(e["fila"], e["campo"]) for e in errores] == [(1, campo)] and dicho in errores[0]["texto"]


@pytest.mark.parametrize("nif, forma, dice", [
    ("00000001R", "", None), ("X0000000T", "", None), ("B00001602", "sociedad", None), ("E00001602", "atribucion", None), ("J00001602", "atribucion", None),
    ("J00001602", "sociedad", None), ("E00001602", "", "Comunidad de bienes"), ("B00001602", "", "es de una sociedad limitada"),
    ("B00001602", "atribucion", "es de una sociedad limitada"), ("00000001R", "atribucion", "es el de una persona"), ("J00001602", "", "sociedad civil"),
    ("G00001602", "", "una asociación"), ("no es un NIF", "sociedad", None)])
def test_la_forma_tiene_que_ser_la_de_su_nif(nif, forma, dice):
    """Una comunidad de bienes llevada como un autónomo sacaba un 130 a su nombre, que no se presenta nunca, y no avisaba nadie."""
    from facturas.importes import nif_valido

    if nif[0] in "BEGJ":  # el dígito de control, el mismo para todas estas letras
        assert nif_valido(nif)
    sale = A.avisos_forma(nif, forma)
    assert sale == [] if dice is None else len(sale) == 1 and sale[0][0] == "antes" and dice in sale[0][1]


def test_un_cliente_nuevo_empieza_con_la_forma_de_su_nif(tmp_path):
    from facturas.cuentas import por_defecto
    from facturas.lanzador import Lanzador

    lz = Lanzador(tmp_path / "despacho.json", abrir_pantalla=lambda b, *a: 9000)
    año = por_defecto()[0]
    for nif, forma in (("E00001602", "atribucion"), ("B00001602", "sociedad"), ("00000020C", ""), ("J00001602", "")):
        lz.abrir(tmp_path / nif, "Negocio Inventado", nif, nueva=True)
        b = Bandeja(tmp_path / nif)
        assert b.hoja(año)["datos"].get("forma", "") == forma
        assert bool([x for g, x in preparar(b, año, 1)["avisos"] if "El NIF del negocio" in x]) == (nif[0] == "J")  # a la J hay que decirle cuál


def test_lo_que_falta_para_repartir_se_avisa(tmp_path):
    b = nueva(tmp_path, filas=())
    p = preparar(b, 2026, 1)
    assert p["130s"] == {} and [x for g, x in p["avisos"] if g == "antes" and x.startswith("Falta decir quiénes forman la comunidad")]
    assert not [m for m in ver(b, 2026, 1)["modelos"] if m["nombre"] == "130"]  # de la comunidad no sale ninguno
    from facturas.resumen import ver as inicio

    x = next(x for x in inicio(b, date(2026, 4, 1))["plazos"] if x["t"] == 1)
    assert "130" not in dict(x["importes"]) and x["entre"] == 0
    uno = {"nif": ANA, "nombre": "Uno, Ana", "parte": "60"}
    for filas, dice in (([uno], "solo hay una persona"), ([uno, {"nif": LUIS, "nombre": "Dos, Luis", "parte": "30"}], "suman 90 %"),
                        ([uno, {"nif": "", "nombre": "Dos, Luis", "parte": "40"}], "Falta el NIF de Luis Dos"),
                        ([uno, {"nif": "B00001651", "nombre": "Socia Inventada SL", "parte": "40"}], "no es una persona"),
                        ([uno, {"nif": LUIS, "nombre": "Dos, Luis", "parte": "40", "desde": "2025-01-01"}], "una fecha o un importe mal escrito")):
        guardar(b, 2026, 1, b.hoja(2026)["version"], {"ingresos": [VENTA], "otros": [], "tratos": {}, "datos": {"epigrafe": "691.2", "forma": "atribucion"}, "participes": filas})
        assert [x for x in avisos(b, gravedad="antes") if dice in x], dice
        assert not [x for x in avisos(b) if "Hay un número mal escrito" in x]  # mandaba a mirar el tipo de gasto de cada proveedor
        if dice == "no es una persona":  # una sociedad entre los que la forman no presenta 130
            assert list(preparar(b, 2026, 1)["130s"]) == [ANA]
    # sin ninguna parte escrita se reparte por igual
    guardar(b, 2026, 1, b.hoja(2026)["version"], {"ingresos": [VENTA], "otros": [], "tratos": {}, "datos": {"epigrafe": "691.2", "forma": "atribucion"},
                                                  "participes": [{"nif": ANA, "nombre": "Uno, Ana"}, {"nif": LUIS, "nombre": "Dos, Luis"}]})
    assert [x for x in avisos(b, gravedad="ojo") if "se reparte a partes iguales" in x]
    assert {k: v[1]["01"] for k, v in preparar(b, 2026, 1)["130s"].items()} == {ANA: 5000, LUIS: 5000}


def test_lo_de_uno_solo_y_lo_de_todos(tmp_path):
    """La cuota de autónomo con el NIF de quien la paga es gasto suyo; sin NIF, de todos, y se avisa. Un sueldo de uno de ellos no es un gasto."""
    cuota = {"fecha": "2026-03-31", "concepto": "G45", "nombre": "Cuota de autónomo", "importe": "300"}
    b = nueva(tmp_path, otros=[cuota | {"nif": ANA}, cuota, {"fecha": "2026-03-31", "concepto": "G04", "nombre": "Luis", "importe": "1000", "nif": LUIS, "retencion": "150"}])
    p = preparar(b, 2026, 1)
    ana, luis = (p["130s"][x][1] for x in (ANA, LUIS))
    # la comunidad: 10.000 menos la cuota sin nombre (300) = 9.700; cada uno 4.850, y el 5 % de eso, difícil justificación
    assert (ana["01"], ana["02"], ana["dificil"]) == (5000 - 500, 150 + 242.5 + 300, 242.5)
    assert (luis["01"], luis["02"]) == (5000 + 500, 150 + 242.5)
    assert [x for x in avisos(b, gravedad="ojo") if x.startswith("La cuota de autónomo sin NIF")]
    assert [x for x in avisos(b, gravedad="ojo") if "Así se ha contado: Luis Dos, 1.000,00" in x]
    assert [x for x in avisos(b, gravedad="antes") if "sueldo con retención de uno de los que forman la comunidad" in x]


def test_el_130_de_cada_uno_con_lo_que_presento(b):
    """Al marcar el trimestre se guarda el de cada uno: el siguiente resta lo que pagó, y si luego cambia se dice de quién."""
    presentar(b, 2026, 1)
    c = b.cierres[2026][1]
    assert c["130"] == {} and set(c["participes"]) == {ANA, LUIS} and c["participes"][ANA]["19"] == 1342  # Marta aún no estaba
    assert not [x for x in avisos(b, 2) if "sale distinto" in x]
    cierres = b.cierres
    cierres[2026][1]["participes"][LUIS] |= {"07": 700.0, "19": 675.0}  # Luis presentó otra cosa
    b.cierres = cierres
    p = preparar(b, 2026, 2)
    assert p["130s"][LUIS][2]["05"] == 700 and p["130s"][ANA][2]["05"] == 1342
    aviso, = [x for x in avisos(b, 2, "antes") if "sale distinto" in x]
    assert aviso.startswith("El 130 del 1.º trimestre (Luis Tornillo Ficticio) ya se presentó y ahora sale distinto: 675,00 € presentado, 743,00 € ahora.")
    deshacer_presentado(b, 2026, 1)
    assert preparar(b, 2026, 2)["130s"][LUIS][2]["05"] == 768


def test_el_justificante_de_uno_va_al_suyo(b):
    from test_presentados import J130

    from facturas.presentados import NoSeEntiende, de_texto, marcar

    suyo = de_texto(J130.format(t=1, i="7.800,00", g="3.960,00", r="743,00").replace("00000001R", LUIS))
    assert marcar(b, [suyo]) == [(2026, 1, ["130"])]
    assert b.cierres[2026][1]["participes"][LUIS]["19"] == 743 and not b.cierres[2026][1].get("130")
    with pytest.raises(NoSeEntiende):  # el de quien no la forma no entra
        marcar(b, [de_texto(J130.format(t=2, i="1,00", g="0,00", r="0,20"))])


def test_el_año_siguiente_empieza_con_quienes_siguen_y_lo_que_ganaron(b):
    for t in (1, 2, 3, 4):
        presentar(b, 2026, t)
    h = b.hoja(2027)
    assert h["datos"]["forma"] == "atribucion"
    assert [(x["nif"], x["parte"]) for x in h["participes"]] == [(ANA, "50"), (LUIS, "40"), (MARTA, "10")]  # la fila de Ana que acabó en junio, no
    assert not [x for x in h["participes"] if x.get("desde") or x.get("hasta") or x.get("beneficio_anterior")]
    p = preparar(b, 2027, 1)
    assert {x["nif"]: x["beneficio_anterior"] for x in p["participes"]} == {ANA: 23040, LUIS: 14320, MARTA: 440}
    assert p["130s"][MARTA][1]["13"] == 100 and p["130s"][LUIS][1]["13"] == 0
    assert [x for g, x in p["avisos"] if g == "ojo" and x.startswith("Lo que ganó cada uno en 2026 (Ana Mecánica Inventada, 23.040,00")]
    # si después cambia lo de 2026, lo que se ganó es lo de ahora, aunque su 130 no haya que corregirlo
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"ingresos": h["ingresos"] | {"4": h["ingresos"]["4"][:-1]}, "version": h["version"] + 1})
    ahora = {x["nif"]: x["beneficio_anterior"] for x in preparar(b, 2027, 1)["participes"]}
    assert ahora == {k: m[4]["03"] for k, m in preparar(b, 2026, 4)["130s"].items()} and ahora[LUIS] < 14320


def test_la_pantalla_y_lo_que_guarda(b):
    v = ver(b, 2026, 3)
    assert [(m["nombre"], m.get("de", "")) for m in v["modelos"]] == [("303", ""), ("130", "Ana Mecánica Inventada"), ("130", "Luis Tornillo Ficticio"),
                                                                      ("130", "Marta Llave Imaginaria"), ("115", "")]
    assert len([m for m in ver(b, 2026, 1)["modelos"] if m["nombre"] == "130"]) == 2  # Marta entra en julio
    antes = b.hoja(2026)
    # otra parte del programa que guarda la hoja sin mandar los partícipes no los borra
    guardar(b, 2026, 3, antes["version"], {"ingresos": antes["ingresos"]["3"], "otros": antes["otros"]["3"], "tratos": antes["tratos"], "datos": antes["datos"]})
    assert b.hoja(2026)["participes"] == antes["participes"]


def test_el_agente_pregunta_por_el_de_cada_uno(b, tmp_path):
    from facturas.despacho import Despacho
    from facturas.mcp import Problema, Servidor

    d = Despacho(tmp_path / "despacho.json")
    d.alta("taller", b.carpeta)
    s, que = Servidor(d), {"cliente": "taller", "año": 2026, "trimestre": 3, "modelo": "130", "casilla": "19"}
    r = s.explicar_casilla(que | {"de": "marta"})
    assert (r["importe"], r["de"]) == (-43, "Marta Llave Imaginaria")
    r = s.explicar_casilla(que)  # sin decir de quién: el del primero, y de quiénes hay más
    assert (r["importe"], r["de"]) == (1105, "Ana Mecánica Inventada") and "Luis Tornillo Ficticio, Marta Llave Imaginaria" in r["nota"]
    with pytest.raises(Problema, match="No hay 130 de esa persona"):
        s.explicar_casilla(que | {"de": "nadie"})


def test_los_ficheros_de_la_sede(b):
    """Uno por persona, con su NIF y su nombre; el que ya no toca se borra."""
    p, hechos = ficheros(b, 2026, 3)
    d = b.carpeta / "trimestres"
    suyos = sorted(f.name for f in hechos if "_130" in f.name)
    assert suyos == [f"2026_3T_130_{n}.txt" for n in (ANA, LUIS, MARTA)] and not p["problemas_aeat"]
    texto = (d / suyos[1]).read_text("latin-1")
    assert LUIS in texto and "E00001602" not in texto and "TORNILLO FICTICIO" in texto
    h = b.hoja(2026)
    quedan = [x for x in h["participes"] if x["nif"] != MARTA]
    guardar(b, 2026, 3, h["version"], {"ingresos": h["ingresos"]["3"], "otros": h["otros"]["3"], "tratos": h["tratos"], "datos": h["datos"], "participes": quedan})
    ficheros(b, 2026, 3)
    assert not (d / f"2026_3T_130_{MARTA}.txt").exists() and (d / f"2026_3T_130_{ANA}.txt").exists()
    # el Excel del trimestre: una tabla por persona, y ninguna de la comunidad
    textos = [str(c) for fila in openpyxl.load_workbook(d / "3T 2026.xlsx").worksheets[0].iter_rows(values_only=True) for c in fila if c]
    assert len([x for x in textos if "130 (IRPF) de " in x]) == 2 and not [x for x in textos if x.endswith("130 (IRPF)")]


def test_el_184_campo_a_campo(b):
    """Las posiciones, del diseño de registro de la AEAT (DR_Modelo_184_2025); las cifras, de `tests/casos/comunidad/CALCULO.md`."""
    fichero, faltan = fichero_informativa(b, 2026, "184")
    assert faltan == [] and fichero.name == "2026_184.184"
    crudo = fichero.read_bytes().decode("latin-1")
    filas = [crudo[i:i + 500] for i in range(0, len(crudo), 500)]
    assert [f[0] + f[75] * (f[0] == "2") for f in filas] == ["1", "2E", "2S", "2S", "2S"]
    en = lambda f, a, z: f[a - 1:z]
    c, e, ana, luis, marta = filas
    assert en(c, 2, 17) == "1842026E00001602" and en(c, 18, 57).rstrip() == "TALLER INVENTADO CB" and en(c, 58, 67) == "T600000000"
    assert en(c, 108, 120) == "1842026000001" and en(c, 136, 146) == "00000000321" and en(c, 157, 171) == "000000008000000"  # tres, comunidad de bienes, empresarial, 80.000 €
    assert en(c, 172, 180) == ANA and en(c, 181, 220).rstrip() == "MECANICA INVENTADA ANA" and en(c, 221, 229) == "000000001"
    assert en(e, 77, 87) == "D01  216912" and en(e, 151, 164) == " 0000008000000" and en(e, 165, 176) == "000002800000" and en(e, 177, 190) == " 0000005200000"
    assert en(e, 278, 289) == "000002400000" and en(e, 302, 313) == "000000400000"  # consumos y alquiler: suman los gastos
    for f, nif, dias, parte, importe, dificil in ((ana, ANA, "365", "0500000", "000002664000", "000000286000"), (luis, LUIS, "365", "0400000", "000001792000", "000000208000"),
                                                  (marta, MARTA, "184", "0100000", "000000224000", "000000026000")):
        assert (en(f, 9, 17), en(f, 18, 26), en(f, 77, 78), en(f, 81, 82), en(f, 83, 85)) == ("E00001602", nif, "42", "1X", dias)
        assert (en(f, 86, 92), en(f, 93, 95), en(f, 96, 108), en(f, 160, 171)) == (parte, "D02", " " + importe, dificil)
    assert sum(int(en(f, 97, 108)) + int(en(f, 160, 171)) for f in (ana, luis, marta)) == int(en(e, 178, 190))  # lo de todos es lo de la comunidad


def test_sin_algo_del_184_no_hay_fichero(b):
    h = b.hoja(2026)
    sin = [x | ({"domicilio": "", "provincia": ""} if x["nif"] == LUIS else {}) for x in h["participes"]]
    guardar(b, 2026, 4, h["version"], {"ingresos": h["ingresos"]["4"], "otros": h["otros"]["4"], "tratos": h["tratos"], "datos": h["datos"], "participes": sin})
    fichero, faltan = fichero_informativa(b, 2026, "184")
    assert fichero is None and faltan == ["De Luis Tornillo Ficticio falta su domicilio y su provincia (en «Trimestre», «Datos del año», «Quiénes la forman»)."]
    from facturas.cierre import lista as cierre

    punto, = [x for x in cierre(b, 2026) if x["que"].startswith("184")]
    assert punto["estado"] == "falta" and "Luis Tornillo Ficticio" in punto["detalle"]


def test_la_hoja_de_los_participes_y_el_390(b):
    ficheros_anual(b, 2026)
    d = b.carpeta / "trimestres"
    libro = openpyxl.load_workbook(d / "Año 2026.xlsx")
    assert "Partícipes" in libro.sheetnames
    textos = " ".join(str(c) for fila in libro["Partícipes"].iter_rows(values_only=True) for c in fila if c is not None)
    assert "Ana Mecánica Inventada" in textos and "26640" in textos
    assert "MECANICA INVENTADA" in (d / "2026_0A_390.txt").read_text("latin-1")  # quien la representa


def test_los_plazos_la_tesoreria_y_la_renta(b):
    from facturas.resumen import ver as inicio
    from facturas.tesoreria import impuestos, prevision

    plazos = inicio(b, date(2027, 1, 10))["plazos"]
    del_4t = next(x for x in plazos if "130" in x["modelos"])
    assert dict(del_4t["importes"])["130"] == 819 + 535 and del_4t["entre"] == 3  # lo negativo de Marta no les resta a los otros
    del_año = next(x for x in plazos if "184" in x["modelos"])
    assert del_año["fecha"] == "2027-02-01" and dict(del_año["importes"])["184"] == 3 and del_año["aparte"]["184"] == "184"
    lista, _ = impuestos(b, date(2027, 1, 1), date(2027, 2, 28), hoy=date(2027, 1, 10))
    assert [x["importe"] for x in lista] == [190, 2730]  # el 115, diez días antes; el 130 no sale de la cuenta de la comunidad: se dice
    assert [x for x in prevision(b, date(2027, 1, 10), a_mano={"saldo": 1000, "fecha": "2027-01-10"})["avisos"] if x.startswith("El pago a cuenta de la renta (130) no se cuenta")]
    a = anual(b, 2026)
    assert a["184"]["neto"] == 52000 and [g for g, x in a["graves"] if "ha cambiado durante el año" in x] == ["revisa"]


def test_en_modulos_se_dice_la_parte_de_cada_uno(tmp_path):
    b = nueva(tmp_path, metodo_irpf="modulos", regimen_iva="simplificado", epigrafe="673.2")
    h = b.hoja(2026)
    guardar(b, 2026, 1, h["version"], {"ingresos": [VENTA], "otros": [], "tratos": {}, "datos": h["datos"], "participes": h["participes"], "modulos": {
        "epigrafe": "673.2", "un_local": "si", "vehiculo": "si", "vehiculos": "0", "poblacion": "30000", "asalariados_antes": "0",
        "enero": {"personal no asalariado": "2", "personal asalariado": "0", "potencia electrica": "10", "mesas": "6", "longitud barra": "8"}}})
    p = preparar(b, 2026, 1)
    assert p["actividad_modulos"] and p["130s"] == {}
    aviso, = [x for g, x in p["avisos"] if g == "antes" and x.startswith("Módulos en una comunidad de bienes")]
    mitad = A.repartir(p["participes"], [("2026-03-28", p["modelos"][-1][1]["13"])])
    assert mitad[0] > 0 and all(A._eur(n) in aviso for n in mitad) and abs(sum(mitad) - p["modelos"][-1][1]["13"]) < 0.005


def test_quien_solo_alquila_no_presenta_130(tmp_path):
    """Alquilar un local sin nadie contratado no es una actividad económica (art. 27.2 de la Ley del IRPF): salía un 130 sin decir nada."""
    b = nueva(tmp_path, epigrafe="861.2", actividad="A01")
    assert [x for x in avisos(b, gravedad="antes") if x.startswith("Alquiler de inmuebles") and "de nadie" in x]
    (tmp_path / "uno").mkdir()
    uno = Bandeja(tmp_path / "uno")
    uno.negocio = {"nombre": "Casera Inventada", "nif": "00000001R"}
    datos = {"epigrafe": "861.2", "actividad": "A01"}
    guardar(uno, 2026, 1, 0, {"ingresos": [VENTA], "otros": [], "tratos": {}, "datos": datos})
    assert [x for x in avisos(uno, gravedad="antes") if x.startswith("Alquiler de inmuebles") and "capital inmobiliario, que aquí no se calcula" in x]
    guardar(uno, 2026, 1, 1, {"ingresos": [VENTA], "otros": [{"fecha": "2026-03-31", "concepto": "G04", "nombre": "Empleada", "importe": "1500", "nif": LUIS, "retencion": "100"}],
                              "tratos": {}, "datos": datos})
    assert not [x for x in avisos(uno) if x.startswith("Alquiler de inmuebles")]
