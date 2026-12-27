"""La pantalla «Contabilidad»: qué enseña y qué guarda (`contable`), y la apertura escrita que no ha llegado a donde cuenta (`apertura`)."""
import json
import shutil
import threading
from pathlib import Path

import pytest

from facturas import contable
from facturas import partidas as P
from facturas.apertura import cotejar
from facturas.bandeja import Bandeja
from facturas.cuentas import preparar, presentar, ver, ver_anual
from facturas.pantalla import servidor
from medicion.casos import _modulo
from test_usuarios import _pedir

# la del hallazgo: un balance de otro programa con IVA a compensar, pérdidas y una máquina a medio amortizar
APERTURA = [{"cuenta": c, "debe": d, "haber": h} for c, d, h in (
    ("572", "20.000", ""), ("213", "12.000", ""), ("2813", "", "4.320"), ("4700", "1.500", ""), ("121", "9.000", ""), ("100", "", "3.000"), ("112", "", "600"), ("113", "", "34.580"))]


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde") / "sl"
    _modulo("sociedad").crear(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "sl", copy_function=shutil.copyfile)
    return Bandeja(tmp_path / "sl")


@pytest.fixture
def pedir(b):
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield _pedir(s)
    s.shutdown()
    s.server_close()


def _apertura(b, filas):
    contable.guardar_apertura(b, 2026, {"version": contable.version(b.hoja(2026), "apertura"), "filas": filas})


# --- cada apartado se guarda por su cuenta ---


def test_guardar_un_apartado_no_estorba_a_los_demas(pedir):
    """Tras guardar un asiento de ajuste, los datos del depósito que se acababan de escribir en la misma página no se podían guardar («Alguien ha cambiado este año…») y
    al recargar se perdían. Y al revés."""
    v, dep = pedir("GET", "/api/contabilidad/2026")[1], pedir("GET", "/api/deposito/2026")[1]
    ajuste = {"fecha": "2026-12-31", "concepto": "Seguro", "apuntes": [{"cuenta": "625", "debe": "100", "haber": ""}, {"cuenta": "410", "debe": "", "haber": "100"}]}
    codigo, r = pedir("POST", "/api/contabilidad/2026/ajustes", {"version": v["ajustes"]["version"], "ajustes": [ajuste]})
    assert codigo == 200 and len(r["ajustes"]["filas"]) == 1
    codigo, g = pedir("POST", "/api/deposito/2026/guardar", {"version": dep["version"], "datos": dep["datos"] | {"tomo": "777"}, "memoria": dep["memoria"]})
    assert codigo == 200 and g["datos"]["tomo"] == "777"
    codigo, r = pedir("POST", "/api/contabilidad/2026/apertura", {"version": v["apertura"]["version"], "filas": v["apertura"]["filas"]})
    assert codigo == 200 and r["apertura"]["origen"] == "Escrita a mano"
    # si es el mismo apartado el que se ha cambiado en otra ventana, se dice y se puede guardar lo de aquí: no se pierde lo escrito
    codigo, r = pedir("POST", "/api/contabilidad/2026/ajustes", {"version": v["ajustes"]["version"], "ajustes": []})
    assert codigo == 409 and "otra ventana" in r["error"] and r["version"] != v["ajustes"]["version"]
    codigo, r = pedir("POST", "/api/contabilidad/2026/ajustes", {"version": r["version"], "ajustes": []})
    assert codigo == 200 and r["ajustes"]["filas"] == []


# --- la apertura escrita y donde cuenta ---


def test_la_apertura_que_no_cuadra_o_no_se_entiende_no_se_guarda(b):
    """Se guardaba con «Apertura guardada», lo que faltaba iba a la 555 y las líneas que no se entendían se perdían de las cuentas."""
    antes = b.hoja(2026)["apertura"]
    for filas, dice in (([{"cuenta": "572", "debe": "100"}, {"cuenta": "100", "haber": "50"}], "no cuadra: faltan 50,00 € al haber"),
                        ([{"cuenta": "banco", "debe": "100"}, {"cuenta": "100", "haber": "100"}], "«banco» no es una cuenta de los grupos 1 a 5"),
                        ([{"cuenta": "600", "debe": "100"}, {"cuenta": "100", "haber": "100"}], "«600» no es una cuenta de los grupos 1 a 5"),
                        ([{"cuenta": "572", "debe": "cien"}, {"cuenta": "100", "haber": "100"}], "«cien», en la 572, no es un importe"),
                        ([{"cuenta": "572", "debe": "100"}, {"cuenta": "", "haber": "100"}], "un importe sin su cuenta"),
                        ([{"cuenta": "188", "debe": "100"}, {"cuenta": "100", "haber": "100"}], "La cuenta 188 no está en el Plan General")):
        with pytest.raises(contable.NoVale) as e:
            _apertura(b, filas)
        assert dice in str(e.value), (dice, str(e.value))
    assert b.hoja(2026)["apertura"] == antes


def test_lo_que_trae_la_apertura_y_no_esta_donde_cuenta(b):
    """El IVA a compensar no llegaba al primer 303 (2.415,00 € en vez de 915,00), nadie preguntaba por las bases negativas y la máquina no se amortizaba nunca, sin un
    aviso ni en Contabilidad, ni en Trimestre, ni en Año, y con «✓ Bienes de inversión dados de alta» en la lista del cierre."""
    from facturas.cierre import lista

    _apertura(b, APERTURA)
    r = P.llevar(b, 2026)
    que = {x["que"]: x for x in r["cotejo"]}
    assert sorted(que) == ["bases", "bienes", "iva"]
    assert "1.500,00 € de IVA a compensar" in que["iva"]["texto"] and que["iva"]["poner"] == [["Poner 1.500,00 € en «Datos del año»", "pendiente", "1.500,00"], ["Se pidió su devolución", "pendiente", "0"]]
    assert "9.000,00 € de pérdidas" in que["bases"]["texto"] and [x[1:] for x in que["bases"]["poner"]] == [["bases_negativas", "9.000,00"], ["bases_negativas", "0"]]
    assert "213 Maquinaria, 12.000,00 €" in que["bienes"]["texto"] and "4.320,00 € ya amortizados" in que["bienes"]["texto"]
    assert [x["texto"] for x in r["cotejo"]] == [x for x in r["avisos"] if x in {c["texto"] for c in r["cotejo"]}]  # también en el Excel y para el agente
    # se dice donde se va a notar, y la lista del cierre no lo da por hecho
    assert preparar(b, 2026, 1)["modelos"][0][0]["71"] == 2415
    del_trimestre = {x["texto"]: x["gravedad"] for x in ver(b, 2026, 1)["avisos"]}
    assert del_trimestre[que["iva"]["texto"]] == "antes" and del_trimestre[que["bienes"]["texto"]] == "revisa" and que["bases"]["texto"] not in del_trimestre
    assert que["iva"]["texto"] not in {x["texto"] for x in ver(b, 2026, 2)["avisos"]}  # solo en el primero sin presentar
    assert que["bienes"]["texto"] in ver_anual(b, 2026)["avisos"]
    puntos = {x["que"]: x for x in lista(b, 2026)}
    assert puntos["Bienes de inversión dados de alta"]["estado"] == puntos["Apertura del año"]["estado"] == "falta"
    # llevarlo a su sitio, con lo que se propone
    for campo, valor in (("pendiente", "1.500,00"), ("bases_negativas", "9.000,00")):
        contable.poner_dato(b, 2026, {"campo": campo, "valor": valor})
    assert preparar(b, 2026, 1)["modelos"][0][0]["71"] == 915
    r = P.llevar(b, 2026)
    assert [x["que"] for x in r["cotejo"]] == ["bienes"] and ("Compensación de bases negativas de años anteriores", -9000) in r["impuesto"]["200"]["filas"]
    # y la máquina, dada de alta con lo que llevaba amortizado, vuelve a amortizarse: 12 % de 12.000 €
    antes = dict(P.pyg(r["asientos"])[0])["8. Amortización del inmovilizado"]
    v = b.bienes
    maquina = {"nombre": "Torno", "clase": "maquinaria", "fecha": "2023-01-01", "valor": "12000", "afecto": "100", "amortizado": "4320", "amortizado_el": "2025-12-31"}
    b.bienes = {"version": v["version"] + 1, "lista": [*v["lista"], maquina]}
    r = P.llevar(b, 2026)
    assert not r["cotejo"] and dict(P.pyg(r["asientos"])[0])["8. Amortización del inmovilizado"] == round(antes - 1440, 2)
    puntos = {x["que"]: x for x in lista(b, 2026)}
    assert puntos["Bienes de inversión dados de alta"]["estado"] == puntos["Apertura del año"]["estado"] == "bien"


def test_el_iva_de_la_apertura_con_el_primer_303_ya_presentado(b):
    """El 303 ya no se puede cambiar: lo que está mal es la apertura, y ya no se avisa en el trimestre."""
    _apertura(b, APERTURA)
    presentar(b, 2026, 1)
    (iva,) = [x for x in P.llevar(b, 2026)["cotejo"] if x["que"] == "iva"]
    assert "ya presentado: corrige la apertura" in iva["texto"] and [x[1:] for x in iva["poner"]] == [["pendiente", "0"]]
    assert not any("cuenta 4700" in x["texto"] for x in ver(b, 2026, 2)["avisos"])


@pytest.mark.parametrize("ya", [False, True])
def test_el_iva_que_se_pidio_devolver_no_se_resta_ni_se_avisa(b, ya):
    """En la 4700 está también lo que se pidió devolver en el último 303, y el aviso no se podía quitar sin restarlo otra vez."""
    _apertura(b, APERTURA)
    if ya:
        presentar(b, 2026, 1)
    paga = preparar(b, 2026, 1)["modelos"][0][0]["71"]
    contable.poner_dato(b, 2026, {"campo": "pendiente", "valor": "0"})
    assert "iva" not in {x["que"] for x in P.llevar(b, 2026)["cotejo"]} and preparar(b, 2026, 1)["modelos"][0][0]["71"] == paga
    assert not any("cuenta 4700" in x["texto"] for x in ver(b, 2026, 1)["avisos"])


def test_cotejar_no_dice_nada_si_coincide_o_no_hay_apertura():
    datos = {"pendiente": 0, "bases_negativas": None, "capital": 3000, "sociedad": True, "sin_303": False}
    assert cotejar(2026, {}, datos, []) == []
    sana = [{"cuenta": "572", "debe": "3000"}, {"cuenta": "100", "haber": "3000"}]
    assert cotejar(2026, {"apertura": sana}, datos, []) == []
    # un terreno no se amortiza; al autónomo no se le habla de bases negativas ni de capital
    assert cotejar(2026, {"apertura": [{"cuenta": "210", "debe": "50.000"}, {"cuenta": "100", "haber": "50.000"}]}, datos | {"capital": 50000}, []) == []
    suyo = [{"cuenta": "121", "debe": "500"}, {"cuenta": "102", "haber": "500"}]
    assert cotejar(2026, {"apertura": suyo}, datos | {"sociedad": False, "capital": None}, []) == []
    (x,) = cotejar(2026, {"apertura": sana}, datos | {"capital": None}, [])
    assert "no está" in x["texto"] and x["poner"][0][1:] == ["capital", "3.000,00"]
    (x,) = cotejar(2026, {"apertura": sana}, datos | {"pendiente": 200}, [])
    assert "la apertura no los trae" in x["texto"]
    # lo que se gastó de una vez, o ya está amortizado del todo, puede no estar en el balance: no hay nada que añadir
    from facturas.bienes import leer as bienes

    impresora = bienes([{"id": "i", "nombre": "Impresora", "clase": "informatica", "fecha": "2024-03-01", "valor": "200", "escaso": "1"}], sociedad=True)[0]
    assert impresora and cotejar(2026, {"apertura": sana}, datos, impresora) == []
    torno = bienes([{"id": "t", "nombre": "Torno", "clase": "maquinaria", "fecha": "2024-01-01", "valor": "10000"}], sociedad=True)[0]
    (x,) = cotejar(2026, {"apertura": sana}, datos, torno)
    assert "hay 10.000,00 € de antes de 2026 y la apertura trae 0,00 €" in x["texto"]


def test_solo_se_llevan_a_datos_del_año_esos_datos(pedir):
    assert pedir("POST", "/api/contabilidad/2026/dato", {"campo": "forma", "valor": ""})[0] == 400
    codigo, r = pedir("POST", "/api/contabilidad/2026/dato", {"campo": "capital", "valor": "tres mil"})
    assert codigo == 409 and "no vale" in r["error"]
    codigo, r = pedir("POST", "/api/contabilidad/2026/dato", {"campo": "capital", "valor": "6.000,00"})
    assert codigo == 200 and [x["que"] for x in r["apertura"]["cotejo"]] == ["capital"]  # la apertura dice 3.000


# --- los ajustes ---


def test_un_ajuste_dice_que_le_pasa(b):
    """El error era el mismo para todo, sin decir cuánto falta, y una cuenta inventada se guardaba."""
    def guardar(ajuste):
        contable.guardar_ajustes(b, 2026, {"version": contable.version(b.hoja(2026), "ajustes"), "ajustes": [*(b.hoja(2026).get("ajustes") or []), ajuste]})

    bueno = {"fecha": "2026-12-31", "concepto": "Multa", "apuntes": [{"cuenta": "678", "debe": "3.000"}, {"cuenta": "410", "haber": "3.000"}], "no_deduce": "si"}
    for cambio, dice in (({"apuntes": [{"cuenta": "678", "debe": "3.000"}, {"cuenta": "410", "haber": "2.950"}]}, "no cuadra: faltan 50,00 € al haber"),
                         ({"fecha": "2025-12-31"}, "la fecha tiene que ser un día de 2026"), ({"fecha": ""}, "falta la fecha"), ({"fecha": "2026-02-31"}, "un día de 2026"),
                         ({"apuntes": [{"cuenta": "619", "debe": "1"}, {"cuenta": "410", "haber": "1"}]}, "La cuenta 619 no está en el Plan"),
                         ({"apuntes": [{"cuenta": "678", "debe": "-5"}, {"cuenta": "410", "haber": "-5"}]}, "van sin signo"),
                         ({"apuntes": [{"cuenta": "678", "debe": "5"}]}, "hacen falta dos líneas"),
                         ({"apuntes": [{"cuenta": "988", "debe": "5"}, {"cuenta": "410", "haber": "5"}]}, "«988» no es una cuenta de los grupos 1 a 7")):
        with pytest.raises(contable.NoVale) as e:
            guardar(bueno | cambio)
        assert dice in str(e.value), (dice, str(e.value))
    guardar(bueno)
    assert b.hoja(2026)["ajustes"][0]["no_deduce"] == "si"
    # una cuenta que ya no se admite pero estaba guardada no impide apuntar otro
    hoja = b.hoja(2026)
    hoja["ajustes"][0]["apuntes"][0]["cuenta"] = "619"
    b.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1})
    guardar({"fecha": "2026-12-31", "concepto": "Otro", "apuntes": [{"cuenta": "629", "debe": "1"}, {"cuenta": "4100001", "haber": "1"}]})
    assert [x["concepto"] for x in b.hoja(2026)["ajustes"]] == ["Multa", "Otro"]


# --- lo pendiente ---


def test_la_contabilidad_dice_lo_que_falta_por_mirar(b, pedir):
    """Con tres facturas de 2026 por revisar salían ocho ✓, ningún aviso, y el depósito terminaba en «Hecho: fírmala y preséntala». Lo que falta, falta también en los
    modelos: cuadrar con ellos no lo dice."""
    from facturas import partidas_excel

    antes = pedir("GET", "/api/contabilidad/2026")[1]
    assert [x["donde"] for x in antes["pendiente"]] == ["/banco"] and "No hay ningún extracto del banco de 2026" in antes["pendiente"][0]["texto"]
    f = next(x for x in b.todas() if x["estado"] == "aprobada")
    with b._db() as db:
        db.execute("INSERT INTO facturas (id, fichero, texto, lectura, datos, motivos, estado, coste) VALUES ('p1', 'otra.pdf', '', '{}', ?, '[]', 'revisar', 0)",
                   (json.dumps(f["datos"] | {"numero_factura": "P-1", "fecha": "2026-11-05"}),))
    (b.carpeta / "sin leer.pdf").write_bytes(b"%PDF-1.4 nueva")
    v = pedir("GET", "/api/contabilidad/2026")[1]
    assert all(x["cuadra"] for x in v["comprobaciones"])
    assert v["pendiente"][0]["texto"] == "Facturas sin revisar, que no están en las cuentas (1): otra.pdf." and v["pendiente"][1]["texto"].startswith("Hay un fichero sin leer en la carpeta")
    codigo, r = pedir("POST", "/api/deposito/2026/preparar", {})
    *mismo, sin_2025 = r["pendiente"]
    assert codigo == 409 and mismo == v["pendiente"] and sin_2025["texto"].startswith("Falta la columna de 2025") and not list((b.carpeta / "trimestres").glob("*.ZIP"))
    codigo, r = pedir("POST", "/api/deposito/2026/preparar", {"con_pendientes": True})
    assert codigo == 200 and (b.carpeta / "trimestres" / r["zip"]).exists()
    import openpyxl

    ws = openpyxl.load_workbook(partidas_excel.excel(b.carpeta / "c.xlsx", P.llevar(b, 2026)))["Comprobaciones"]
    assert v["pendiente"][0]["texto"] in [c.value for c in ws["A"]]


def test_el_balance_a_mitad_de_año(b):
    """A 30 de junio: solo lo apuntado hasta ese día, sin el impuesto del año, y cuadra."""
    v, entero = contable.ver(b, 2026, "2026-06-30"), contable.ver(b, 2026)
    assert v["hasta"] == "2026-06-30" and v["balance"]["total_activo"] == v["balance"]["total_pasivo"] != entero["balance"]["total_activo"]
    partidas = dict(v["pyg"]["filas"])
    assert partidas["1. Importe neto de la cifra de negocios"] == 130000 and not any("Impuesto" in x for x in partidas)
    assert contable.ver(b, 2026, "2026-06-29")["hasta"] == "" and contable.ver(b, 2026, "2026-06-29")["balance"] == entero["balance"]


# --- el año anterior, llevado con otro programa ---

BALANCE = [["Cuenta", "Nombre", "Saldo deudor", "Saldo acreedor"], ["57200000", "Banco", 34000, 0], ["21300000", "Maquinaria", 12000, 0], ["28130000", "Amortización", 0, 4320],
           ["10000000", "Capital", 0, 3000], ["11200000", "Reserva legal", 0, 600], ["11300000", "Reservas", 0, 28080], ["60000000", "Compras", 50000, 0], ["64000000", "Sueldos", 20000, 0],
           ["68100000", "Amortización", 1440, 0], ["63000000", "Impuesto", 2560, 0], ["70500000", "Ventas", 0, 84000]]


def test_las_cifras_del_año_anterior_salen_del_balance_de_otro_programa(b, pedir):
    """Las cuentas de quien venía de otro programa salían solo con la columna de este año, también en el depósito, sin decirlo. El balance de sumas y saldos sin cerrar que ya
    se sabía leer trae el año anterior entero. A mano: 84.000 − 50.000 − 20.000 − 1.440 − 2.560 = 10.000 € de resultado; activo, 34.000 + 12.000 − 4.320 = 41.680 €."""
    from facturas.cuentas_anuales import preparar as cuentas
    from facturas.deposito import xbrl
    from facturas.enlace import leer_balance
    from test_enlace import _xlsx

    assert cuentas(b, 2026)["anterior"] is None and "Falta la columna de 2025" in cuentas(b, 2026)["sin_anterior"]
    filas, gastos, avisos = leer_balance("balance.xlsx", _xlsx(BALANCE))
    assert {"cuenta": "129", "debe": "", "haber": "10.000,00"} in filas and [x["cuenta"] for x in gastos] == ["600", "6300", "640", "681", "705"] and "no estaba cerrado" in avisos[0]
    version = contable.version(b.hoja(2026), "apertura")
    codigo, r = pedir("POST", "/api/contabilidad/2026/apertura", {"version": version, "filas": filas, "anterior": gastos[1:]})
    assert codigo == 409 and "dan un resultado de 60.000,00 € y en la apertura la 129 lleva 10.000,00 €" in r["error"]
    codigo, r = pedir("POST", "/api/contabilidad/2026/apertura", {"version": version, "filas": filas, "anterior": gastos})
    assert codigo == 200 and r["cuentas_anuales"]["hay_anterior"] and r["apertura"]["anterior"] == gastos
    ca = cuentas(b, 2026)
    antes = ca["anterior"]
    assert (antes["10000"], antes["30000"], antes["21700"], antes["49500"], antes["40100"], antes["40600"], antes["41900"]) == (41680, 41680, 10000, 10000, 84000, -20000, -2560)
    assert not ca["sin_anterior"] and "Se comparan con las del ejercicio anterior." in dict(ca["memoria"])["2. Bases de presentación de las cuentas anuales"]
    texto = xbrl(ca, ca["datos"]).decode()
    assert '<pgc-07-c-bs:TotalActivo decimals="2" contextRef="I2025" unitRef="euro">41680.00<' in texto and 'contextRef="D2025"' in texto
    # sin ellos, al menos, no se da por hecho en la lista del cierre
    from facturas.cierre import lista

    assert next(x for x in lista(b, 2026) if x["que"] == "Las cifras de 2025 al lado de las de 2026")["estado"] == "bien"


def test_la_sociedad_que_empieza_no_tiene_año_anterior(tmp_path):
    from facturas.cuentas_anuales import preparar as cuentas

    _modulo("sociedad_nueva").crear(tmp_path / "sl")
    ca = cuentas(Bandeja(tmp_path / "sl"), 2025)
    assert ca["anterior"] is None and not ca["sin_anterior"] and "Es el primer ejercicio de la sociedad" in dict(ca["memoria"])["2. Bases de presentación de las cuentas anuales"]


# --- el reparto del resultado ---


def _reparto(b, filas, retencion=""):
    contable.guardar_reparto(b, 2026, {"version": contable.version(b.hoja(2026), "reparto"), "filas": filas, "retencion": retencion})


def test_el_reparto_que_acuerda_la_junta(b, tmp_path):
    """La aplicación del resultado era una tabla de solo lectura: todo a reservas voluntarias, también en la certificación, en el XBRL y en la apertura del año siguiente, y no
    había dónde escribir un dividendo. A mano: 76.465,57 € de resultado; 20.000 a los socios, con 3.800 de retención (19 %, art. 101.4 de la Ley del IRPF), y 56.465,57 a
    reservas. La retención se ingresa con el 123 del 2.º trimestre, hasta el 20 de julio."""
    from facturas.banco import Banco
    from facturas.cuentas_anuales import excel, preparar as cuentas
    from facturas.deposito import preparar as depositar, xbrl

    assert [x[1:] for x in cuentas(b, 2026)["aplicacion"]] == [("113", 76465.57)]
    for filas, dice in (({"526": "20.000", "113": "56.465"}, "faltan 0,57 €"), ({"526": "80.000"}, "sobran 3.534,43 €"), ({"526": "veinte mil"}, "«veinte mil», en «A dividendos», no es un importe"),
                        ({"526": "-1", "113": "76.466,57"}, "no es un importe")):
        with pytest.raises(contable.NoVale) as e:
            _reparto(b, filas)
        assert dice in str(e.value), (dice, str(e.value))
    with pytest.raises(contable.NoVale, match="no más que el dividendo"):
        _reparto(b, {"526": "20.000", "113": "56.465,57"}, "20.001")
    _reparto(b, {"526": "20.000", "113": "56.465,57"})
    ca = cuentas(b, 2026)
    assert ca["aplicacion"] == [("A reservas voluntarias", "113", 56465.57), ("A dividendos", "526", 20000)] and ca["reparto"]["retencion"] == 3800 and not ca["reparto"]["avisos"]
    # va a la memoria, a la certificación, al XBRL y al Excel
    assert "A dividendos: 20.000,00 €" in dict(ca["memoria"])["3. Aplicación de resultados"]
    texto = xbrl(ca, ca["datos"]).decode()
    assert "AplicacionResultadosPropuestaAplicacionADividendos contextRef=\"D2026\" unitRef=\"euro\" decimals=\"2\">20000.00<" in texto
    (tmp_path / "sale").mkdir()
    r = depositar(b, 2026, tmp_path / "sale", con_pendientes=True)
    assert "a dividendos, 20.000,00".encode("cp1252") in b"".join(r["certificacion"].read_bytes().split(b") Tj T* ("))
    import openpyxl

    hoja = openpyxl.load_workbook(excel(tmp_path / "ca.xlsx", ca))["Aplicación del resultado"]
    assert ("A dividendos", "526", 20000) in [f[:3] for f in hoja.iter_rows(values_only=True)]
    # y a la apertura de 2027: el dividendo espera en la 129 al día de la junta (15 de junio, lo que se certifica) y entonces se debe a los socios
    r = P.llevar(b, 2027)
    abre = {x["cuenta"]: round(x["haber"] - x["debe"], 2) for x in r["asientos"][0]["apuntes"]}
    assert abre["129"] == 20000 and abre["113"] == round(30400 + 56465.57, 2)
    (dado,) = [a for a in r["asientos"] if a["concepto"] == "Dividendo con el resultado de 2026"]
    assert dado["fecha"] == "2027-06-15" and [(x["cuenta"], x["debe"], x["haber"]) for x in dado["apuntes"]] == [("129", 20000, 0), ("526", 0, 16200), ("4751", 0, 3800)]
    assert any("se retienen 3.800,00 €" in x and "modelo 123 hasta el 20/07/2027" in x and "193, en enero de 2028" in x for x in r["avisos"])
    # lo que se paga en el banco lo salda: el dividendo, dicho por una persona; la retención, sola, por su importe y su mes
    banco = Banco(b)
    banco.meter("e.csv", "Fecha;Concepto;Importe\n16/06/2027;TRANSFERENCIA A SOCIO;-16200,00\n20/07/2027;IMPUESTOS AEAT MODELO 123;-3800,00\n".encode())
    banco.no_lleva(next(m["id"] for m in banco.ver()["movimientos"] if m["importe"] == -16200), "dividendo")
    mayor = P.mayor(P.llevar(b, 2027)["asientos"])
    assert mayor["526"]["saldo"] == 0 and "555" not in mayor and mayor["4751"]["apuntes"][-1]["debe"] == 3800


def test_la_retencion_del_dividendo_se_ingresa_en_dia_habil():
    """El 20 de julio de 2025 fue domingo: el plazo del 123 acabó el lunes 21."""
    diario = P.Diario(2025)
    P._dividendo(diario, type("Sin", (), {"hoja": lambda self, año: {}})(), 2025, 1000, 190)
    assert diario.asientos[0]["fecha"] == "2025-06-30" and "modelo 123 hasta el 21/07/2025" in diario.avisos[0]


def test_lo_que_la_ley_no_deja_repartir_se_dice(tmp_path):
    """Reserva legal: el 10 % del beneficio hasta el 20 % del capital (art. 274). Dividendo: si el patrimonio neto no queda por debajo del capital (art. 273.2)."""
    from facturas.cuentas_anuales import avisos_reparto, repartir

    propuesta = [("A reserva legal", "112", 1000), ("A reserva de capitalización (indisponible)", "1148", 500), ("A reservas voluntarias", "113", 8500)]
    filas, retencion, error = repartir({"filas": {"526": "9.000", "113": "1.000"}, "retencion": "0"}, propuesta, 10000)
    assert filas == [("A reservas voluntarias", "113", 1000), ("A dividendos", "526", 9000)] and retencion == 0 and not error
    legal, neto, capitalizacion = avisos_reparto(filas, propuesta, {"20000": 60000}, 60000)
    assert "tienen que ir 1.000,00 €" in legal and "se queda en 51.000,00 €, menos que el capital (60.000,00 €)" in neto and "dotar 500,00 €" in capitalizacion
    assert avisos_reparto(propuesta, propuesta, {"20000": 60000}, 60000) == []
    # las cuentas cambian después de escribirlo: la diferencia, a reservas, y se dice; si no cabe, la propuesta
    escrito = {"filas": {"526": "9.000", "113": "1.000"}}
    filas, retencion, error = repartir(escrito, propuesta, 9500)
    assert [x[1:] for x in filas] == [("113", 500), ("526", 9000)] and retencion == 1710 and "sobran 500,00 €" in error
    assert repartir(escrito, propuesta, 5000)[0] == propuesta and "sobran 5.000,00 €" in repartir(escrito, propuesta, 5000)[2]
    assert repartir(escrito, [("A resultados negativos de ejercicios anteriores", "121", 300)], -300) == ([("A resultados negativos de ejercicios anteriores", "121", 300)], 0, "")
    assert repartir({}, propuesta, 10000) == (propuesta, 0, "")


def test_con_el_reparto_descuadrado_no_hay_deposito(b, tmp_path):
    from facturas.deposito import Incompleto, preparar as depositar

    _reparto(b, {"526": "20.000", "113": "56.465,57"})
    contable.guardar_ajustes(b, 2026, {"version": contable.version(b.hoja(2026), "ajustes"), "ajustes": [
        {"fecha": "2026-12-31", "concepto": "Seguro", "apuntes": [{"cuenta": "625", "debe": "100"}, {"cuenta": "410", "haber": "100"}]}]})
    with pytest.raises(Incompleto, match="El reparto del resultado que está escrito suma 76.465,57 €"):
        depositar(b, 2026, tmp_path, con_pendientes=True)
    contable.guardar_reparto(b, 2026, {"version": contable.version(b.hoja(2026), "reparto")})  # de vuelta a la propuesta
    assert depositar(b, 2026, tmp_path, con_pendientes=True)["zip"].exists()


def test_el_agente_ve_lo_que_falta_como_la_pantalla(b, tmp_path):
    """Al agente se le decía que la contabilidad cuadraba sin lo que quedaba por mirar, y que la memoria estaba lista con cifras que ya no eran las de las cuentas."""
    from facturas.despacho import Despacho
    from facturas.mcp import Servidor
    from facturas.propuestas import Propuestas
    from test_ajustes import _llamar
    from test_pantalla import BUENA, meter

    (d := Despacho(tmp_path / "conf" / "despacho.json")).alta("sl", b.carpeta)
    meter(b, "por mirar", BUENA | {"fecha": "2026-05-04"})
    r = _llamar(s := Servidor(d), "contabilidad", cliente="sl", anio=2026, que="comprobaciones")[1]
    assert any("sin revisar" in x and "por mirar.pdf" in x for x in r["pendiente"]) and r["pendiente"] == [x["texto"] for x in contable.ver(b, 2026)["pendiente"]]
    r = _llamar(s, "contabilidad", cliente="sl", anio=2026, que="deposito")[1]
    assert r["listo"] and r["falta"] == contable.deposito(b, 2026)["falta"] == []
    # propone sobre la memoria de ahora: lo que nadie ha tocado sigue a las cuentas aunque ya se haya guardado
    dep = contable.deposito(b, 2026)
    de_socios = "12. Operaciones con partes vinculadas"
    contable.guardar_deposito(b, 2026, {"version": dep["version"], "datos": dep["datos"], "memoria": [[t, "No ha habido." if t == de_socios else x] for t, x in dep["memoria"]]})
    contable.guardar_ajustes(b, 2026, {"version": contable.version(b.hoja(2026), "ajustes"),
                                       "ajustes": [{"fecha": "2026-12-31", "concepto": "Provisión", "apuntes": [{"cuenta": "678", "debe": "1000", "haber": ""}, {"cuenta": "410", "debe": "", "haber": "1000"}]}]})
    r = _llamar(s, "contabilidad", cliente="sl", anio=2026, que="deposito")[1]
    assert not r["listo"] and r["falta"] == contable.deposito(b, 2026)["falta"] and "«7. Pasivos financieros» dice" in r["falta"][0]
    r = _llamar(s, "proponer_memoria", cliente="sl", anio=2026, apartado="3. Aplicación de resultados", texto="Todo el beneficio, a reservas voluntarias.", motivo="x")[1]
    (x,) = Propuestas(b).ver("pendiente")
    assert x["datos"]["texto_antes"] == dict(map(tuple, contable.deposito(b, 2026)["borrador"]))["3. Aplicación de resultados"]  # al lado se enseña lo de ahora, no lo que se guardó
    Propuestas(b).rechazar(r["id"], por="ana")
    r = _llamar(s, "proponer_memoria", cliente="sl", anio=2026, apartado="13. Otra información", texto="Período medio de pago: 30 días.", motivo="x")[1]
    Propuestas(b).aceptar(r["id"], por="ana")
    ahora = contable.deposito(b, 2026)
    memoria, borrador = dict(map(tuple, ahora["memoria"])), dict(map(tuple, ahora["borrador"]))
    assert memoria["3. Aplicación de resultados"] == borrador["3. Aplicación de resultados"] != dict(map(tuple, dep["borrador"]))["3. Aplicación de resultados"]
    assert memoria[de_socios] == "No ha habido." and memoria["13. Otra información"] == "Período medio de pago: 30 días."
    # quien no es una sociedad no deposita nada
    _modulo("bar").crear(tmp_path / "bar")
    d.alta("bar", tmp_path / "bar")
    error, dice = _llamar(s, "contabilidad", cliente="bar", anio=2026, que="deposito")
    assert error and "son de las sociedades" in dice


def test_lo_presentado_y_lo_que_cambia_despues(b):
    """El 200 presentado con otra cifra que la de ahora: qué cambia, qué se hace y el enlace; y cada aviso, con a dónde lleva."""
    from facturas.cuentas import presentar_aparte

    presentar_aparte(b, 2026, ["200"])
    v = contable.ver(b, 2026)
    assert list(v["marcas"]) == ["200"] and v["impuesto"]["cambiados"] == [] and len(v["avisos_donde"]) == len(v["avisos"])
    era = v["impuesto"]["200"]["diferencial"]
    contable.guardar_ajustes(b, 2026, {"version": v["ajustes"]["version"],
                                       "ajustes": [{"fecha": "2026-12-31", "concepto": "Provisión", "apuntes": [{"cuenta": "678", "debe": "1000", "haber": ""}, {"cuenta": "410", "debe": "", "haber": "1000"}]}]})
    v = contable.ver(b, 2026)
    (x,) = v["impuesto"]["cambiados"]
    assert (x["clave"], x["era"], x["es"]) == ("200", era, v["impuesto"]["200"]["diferencial"]) and x["dicho"] == "200 de 2026" and "rectificativa" in x["hacer"] and x["corrige"]
    dice = next(i for i, a in enumerate(v["avisos"]) if "consta como presentado" in a)
    assert v["avisos_donde"][dice]["enlace"] == "/contabilidad#2026/impuesto"
    v = contable.ver(b, 2027)  # el año siguiente abre con ese cierre, y lleva al que ha cambiado
    dice = next(i for i, a in enumerate(v["avisos"]) if a.startswith("La apertura sale del cierre de 2026, que ha cambiado"))
    assert v["avisos_donde"][dice]["enlace"] == "/contabilidad#2026/impuesto"


# --- el guion de la página, con lo que da el servidor de verdad ---

GUION_CON_DATOS = r"""
process.on('unhandledRejection', e => { console.error(e); process.exit(1); });
const datos = JSON.parse(fs.readFileSync(process.env.DATOS, 'utf8')), pedidos = [], respuestas = {};
const elemento = () => cosa({ dataset: {}, hidden: false, value: '' });
const ctx = pagina([GUION.replace('contabilidad.js', 'comun.js'), GUION], { setInterval() {}, addEventListener() {}, window: cosa(), navigator: cosa(), localStorage: cosa(), sessionStorage: cosa(), Node: class {}, Event: class {}, File: class {},
  document: { addEventListener() {}, getElementById: id => ids[id] ||= elemento(), querySelector: elemento, querySelectorAll: () => [], createElement: elemento, createTextNode: elemento, documentElement: elemento(), body: cosa(),
    activeElement: null, title: '' }, MutationObserver: class { observe() {} }, ResizeObserver: class { observe() {} }, hayTamano: false, requestAnimationFrame() {},
  fetch: async (ruta, x) => {
    const que = ruta.replace('/api/', '');
    pedidos.push(x ? `${que} ${x.body}` : que);
    const r = respuestas[que] || datos[que] || {};
    return { ok: r.ok !== false, status: r.ok === false ? 409 : 200, json: async () => structuredClone(r) };
  } }, true);
const hacer = codigo => vm.runInContext(codigo, ctx);
hacer('irACasilla = () => {}');  // buscar y señalar un sitio es de la página de verdad
await espera(150);
"""


def _pagina(tmp_path, b, caso, año=2026):
    """Lo que escribe `caso` con la página de contabilidad cargada y las respuestas de verdad de ese negocio."""
    from facturas.pgc import plan
    from test_repaso_pantallas import _node

    def de(hacer):
        try:
            return hacer(b, año)
        except contable.NoVale as e:
            return {"error": str(e)}
    f = tmp_path / "datos.json"
    f.write_text(json.dumps({"perfil": {"nivel": "profesional"}, "contabilidad": contable.ver(b, año), f"contabilidad/{año}": contable.ver(b, año), f"contabilidad/{año}/cierre": de(contable.cierre),
                             f"contabilidad/{año}/diario": de(contable.diario), f"deposito/{año}": de(contable.deposito), "contabilidad/plan": plan()}), encoding="utf-8")
    return _node(tmp_path, "contabilidad.js", GUION_CON_DATOS + caso, DATOS=str(f))


@pytest.mark.parametrize("perfil, dice", [
    ("sociedad", ["Balance a 31/12/2026", "Modelo 200 de 2026", " [00501]", "Base [01]", "Aplicación del resultado", "Depósito"]),
    ("bar", ["Balance a 31/12/2026", "Capital (del titular)"]),
    ("recargo", ["Para cerrar 2026"]),  # va por libros registro: solo la lista del cierre
])
def test_la_pagina_se_pinta_con_lo_que_da_el_servidor(perfil, dice, tmp_path):
    """El servidor había cambiado lo que da (el mayor aparte, el reparto en lugar de la aplicación) y la página se quedaba a medias, con «Cannot read properties of undefined»."""
    _modulo(perfil).crear(tmp_path / "x")
    b = Bandeja(tmp_path / "x")
    v = contable.ver(b, 2026)
    cuenta = next((x["cuenta"] for x in v.get("sumas", ())), "")
    r = _pagina(tmp_path, b, f"""
    if (!hacer('Boolean(d.error)')) {{ await hacer("verMayor('{cuenta}')"); await hacer('verAsiento(1)'); }}
    console.log(JSON.stringify({{ dichos: dichos.map(String), pedidos, error: hacer("d.error || ''") }}));
    """)
    dichos = " | ".join(r["dichos"])
    for x in dice:
        assert x in dichos or x in (Path(contable.__file__).parent / "web" / "contabilidad.html").read_text(encoding="utf-8"), x
    assert "undefined" not in dichos and "NaN" not in dichos and "[object" not in dichos.replace("[object Object]", "")
    assert bool(r["error"]) == (perfil == "recargo") and (f"deposito/{2026}" in r["pedidos"]) == (perfil == "sociedad")
    if perfil != "recargo":
        assert f"Mayor de la {cuenta}" in dichos and "Asiento" in dichos


def test_la_pagina_no_pierde_lo_que_esta_a_medio_escribir(b, tmp_path):
    """Al guardar un apartado, los que están escritos y sin guardar ni se piden ni se pintan de nuevo, y siguen con la versión con que se abrieron. Si otro lo ha guardado
    entretanto, lo escrito sigue ahí y se elige con qué quedarse."""
    r = _pagina(tmp_path, b, """
    const antes = pedidos.length, era = hacer("({ ...version })");
    hacer("sucio.add('deposito'); sucio.add('apertura')");
    respuestas['contabilidad/2026'] = structuredClone(datos['contabilidad/2026']);
    respuestas['contabilidad/2026'].apertura.version = respuestas['contabilidad/2026'].cuentas_anuales.reparto.version = 'otra';
    await hacer("pedir('contabilidad/2026').then(r => repintar(r, 'Hecho.'))");
    const sale = { pedidos: pedidos.slice(antes), era, version: hacer("({ ...version })"), sucio: hacer("[...sucio]") };
    respuestas['contabilidad/2026/reparto'] = { ok: false, error: 'Esto se ha cambiado en otra ventana después de abrir esta página.', version: 'nueva' };
    hacer("sucio.add('reparto')");
    dichos.length = 0;
    sale.guardado = await hacer("guardarReparto(() => ({ filas: { 113: '1' }, retencion: '' }), 'Hecho.')");
    sale.dice = dichos.map(String);
    sale.sigue = hacer("sucio.has('reparto')");
    console.log(JSON.stringify(sale));
    """)
    assert "contabilidad/2026/cierre" in r["pedidos"] and "deposito/2026" not in r["pedidos"] and sorted(r["sucio"]) == ["apertura", "deposito"]
    assert r["version"]["apertura"] == r["era"]["apertura"] and r["version"]["deposito"] == r["era"]["deposito"] and r["version"]["reparto"] == "otra"
    assert r["guardado"] is False and r["sigue"] is True
    assert {"Guardar lo de aquí, en vez de aquello", "Quedarme con aquello"} <= set(r["dice"])


def test_la_pagina_dice_lo_que_falta_para_cuadrar(b, tmp_path):
    r = _pagina(tmp_path, b, """
    const lineas = { a: [{ cuenta: '678', debe: '3.000', haber: '' }, { cuenta: '410', debe: '', haber: '2.950' }], b: [{ cuenta: '678', debe: 'x', haber: '' }] };
    const dice = (debe, haber, mal = false) => hacer(`comoCuadra({ debe: ${debe}, haber: ${haber}, mal: ${mal} })`);
    console.log(JSON.stringify({ sumas: [dice(3000, 2950), dice(10, 10), dice(1, 2), dice(0, 0), dice(5, 0, true)], nombres: ['678', '4300012', '619', '1'].map(c => hacer(`nombreCuenta('${c}')`)) }));
    """)
    assert r["sumas"] == ["Debe 3.000,00 € · Haber 2.950,00 € · faltan 50,00 € al haber", "Debe 10,00 € · Haber 10,00 € · cuadra", "Debe 1,00 € · Haber 2,00 € · faltan 1,00 € al debe", "",
                          "Debe 5,00 € · Haber 0,00 € · hay un importe que no se entiende"]
    assert r["nombres"] == ["Gastos excepcionales (donativos)", "Clientes (euros)", "", ""]


def test_lo_que_guarda_un_gasto_sin_factura_tiene_su_columna(tmp_path):
    """Al guardar el trimestre se manda lo que hay en las casillas de cada línea: lo que no tiene la suya se pierde. La Seguridad Social del trabajador y lo que no se deduce
    solo se podían escribir por fuera, y al tocar el trimestre desaparecían."""
    from facturas.apuntes import OTRO, OTRO_MAS
    from test_repaso_pantallas import _node

    r = _node(tmp_path, "trimestre.js", """
    process.on('unhandledRejection', () => {});
    const ctx = pagina(GUION, { pedir: async () => ({}), setInterval() {}, addEventListener() {}, window: cosa(), navigator: cosa(), Intl });
    ctx.tr = { querySelectorAll: () => [{ dataset: { k: 'ss' }, value: ' 130 ' }, { dataset: { k: 'no_deduce' }, type: 'checkbox', value: 'on', checked: true }, { dataset: { k: 'otra' }, type: 'checkbox', value: 'on', checked: false }] };
    console.log(JSON.stringify([vm.runInContext('COLUMNAS.otros.map(c => c[0])', ctx), vm.runInContext('leerFila(tr)', ctx)]));
    """)
    assert r == [[*OTRO, *OTRO_MAS], {"ss": "130", "no_deduce": "si", "otra": ""}]
    # la que este negocio usa en otro trimestre no se esconde en este
    b = Bandeja(tmp_path / "x")
    assert not {*ver(b, 2026, 2)["usadas"]} & {*OTRO_MAS}
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 1, "otros": {"1": [{"fecha": "2026-01-31", "concepto": "G04", "nombre": "Nómina", "importe": "1500", "ss": "97,50"}]}})
    assert "ss" in ver(b, 2026, 2)["usadas"] and "no_deduce" not in ver(b, 2026, 2)["usadas"]
