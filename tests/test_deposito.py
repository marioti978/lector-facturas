import re
import shutil
import threading
import xml.etree.ElementTree as ET
import zipfile

import pytest

from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.cuentas_anuales import huella
from facturas.cuentas_anuales import preparar as cuentas
from facturas.deposito import Incompleto, Pendiente, claves, leer_datos, nombre_zip, preparar
from facturas.ejemplo import crear as ejemplo
from test_sociedades import _sociedad

DATOS = {
    "forma": "SL",
    "domicilio": "Calle Inventada, 1",
    "municipio": "Soria",
    "cp": "42001",
    "actividad": "Bar",
    "cnae": "5630",
    "registro": "42007",
    "tomo": "100",
    "folio": "20",
    "hoja": "SO-1234",
    "fijos": "0",
    "no_fijos": "0",
    "fijos_h": "0",
    "fijos_m": "0",
    "no_fijos_h": "0",
    "no_fijos_m": "0",
    "consejo": "1",
    "consejo_m": "0",
    "paginas": "6",
    "presentante": "Gestoría Inventada",
    "presentante_nif": "00000002W",
    "presentante_domicilio": "Calle Otra, 2",
    "presentante_cp": "42002",
    "presentante_ciudad": "Soria",
    "pmp": "30",
    "junta": "universal",
    "junta_fecha": "2027-06-15",
    "junta_lugar": "Soria",
    "votos": "unanimidad",
    "acta": "junta",
    "certifica": "Ana Pérez Gómez",
    "cargo": "administrador",
    "expedida": "2027-06-16",
    "auditoria": "no",
    "administradores": ["Pérez Gómez, Ana"],
    "titulares": [
        {
            "nombre": "Pérez Gómez, Ana",
            "tipo_doc": "1",
            "doc": "00000003A",
            "pais_doc": "ES",
            "nacimiento": "1980-05-02",
            "nacionalidad": "ES",
            "residencia": "ES",
            "directa": "100",
        }
    ],
}


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def sl(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(b, 2025, 20000)
    _sociedad(b, 2026, 30000)
    Banco(b).meter(
        "e.csv",
        "Fecha;Concepto;Importe;Saldo\n02/01/2025;ALGO;-1,00;9.999,00\n02/01/2026;OTRO;-1,00;9.998,00\n".encode(),
    )
    return b


def _completa(b):
    hoja = b.hoja(2026)
    memoria = [
        [t, re.sub(r"\[[^\]]*\]", "dato", x)] for t, x in cuentas(b, 2026)["memoria"]
    ]
    b.guardar_hoja(
        2026,
        hoja
        | {"deposito": DATOS, "memoria_final": memoria, "version": hoja["version"] + 1},
    )


def test_datos_que_faltan():
    d, falta = leer_datos({})
    assert (
        "Domicilio social" in falta
        and any("Titular real" in f for f in falta)
        and any("Administradores" in f for f in falta)
    )
    d, falta = leer_datos(
        DATOS | {"cp": "4200", "cnae": "56", "registro": "99999", "consejo_m": "3"}
    )
    assert {f.split(":")[0] for f in falta} == {
        "Código postal",
        "CNAE 2025",
        "Registro Mercantil",
        "Mujeres en el órgano de administración",
    }
    assert leer_datos(DATOS)[1] == []


def test_deposito_completo(sl, tmp_path):
    with pytest.raises(Incompleto, match="Faltan datos"):
        preparar(sl, 2026, tmp_path)
    hoja = sl.hoja(2026)
    sl.guardar_hoja(2026, hoja | {"deposito": DATOS, "version": hoja["version"] + 1})
    with pytest.raises(Incompleto, match="memoria"):
        preparar(
            sl, 2026, tmp_path
        )  # la memoria del borrador tiene huecos por completar
    _completa(sl)
    with pytest.raises(Pendiente) as e:  # hay facturas por revisar, que cambiarían las cuentas: se hace si una persona lo confirma
        preparar(sl, 2026, tmp_path)
    assert e.value.cosas[0]["texto"].startswith("Facturas sin revisar") and e.value.cosas[0]["donde"] == "/" and not list(tmp_path.glob("*.ZIP"))
    r = preparar(sl, 2026, tmp_path, con_pendientes=True)
    assert (
        r["zip"].name
        == "4200700000001R20261.ZIP"
        == nombre_zip(DATOS, "00000001R", 2026)
    )
    z = zipfile.ZipFile(r["zip"])
    assert [i.filename for i in z.infolist()] == [
        "DEPOSITO.XBRL",
        "DEPOSITO.XML",
        "MEMORIA.TXT",
    ]
    assert all(
        i.compress_type == zipfile.ZIP_DEFLATED
        and "/" not in i.filename
        and not i.flag_bits & 1
        for i in z.infolist()
    )
    assert (
        r["huella"] == huella(r["zip"])
        and r["huella"].encode() in r["certificacion"].read_bytes()
    )
    assert r["certificacion"].read_bytes().startswith(b"%PDF-1.4")

    x = ET.fromstring(z.read("DEPOSITO.XML"))
    assert [e.text for e in x.find("Cabecera")] == [
        "00000001R",
        "Bar de Ejemplo",
        "Pymes",
        "Castellano",
        "false",
        "2026",
    ]
    k = {int(c.find("Codigo").text): c.find("Valor").text for c in x.find("Claves")}
    # nota 1 del anexo II: balance, pérdidas y ganancias y memoria de pymes; hoja de identificación; autocartera; certificación; en euros;
    # sin otros documentos; declaración medioambiental y titular real
    assert k[8081010] == "333001001001E00010100000"
    assert (
        k[8081001],
        k[8081997],
        k[8099000],
        k[8009050],
        k[8230001],
        k[8230005],
        k[8230008],
        k[8091001],
    ) == (
        "Soria",
        "000311226",
        "1",
        "1",
        "Pérez Gómez, Ana",
        "02.05.1980",
        "100.00",
        "Pérez Gómez, Ana",
    )

    xbrl = z.read("DEPOSITO.XBRL").decode()
    ca = cuentas(sl, 2026)
    total = re.search(
        r'<pgc-07-c-bs:TotalActivo decimals="2" contextRef="I2026" unitRef="euro">([^<]+)<',
        xbrl,
    )[1]
    assert (
        float(total) == ca["actual"]["10000"] and 'contextRef="I2025"' in xbrl
    )  # con la comparativa de 2025
    assert (
        "Xcode_ACC.CNAE25.5630" in xbrl
        and "Xcode_LFC.023" in xbrl
        and "Xcode_RCI.42" in xbrl
    )
    assert "AplicacionResultadosPropuestaAplicacionAReservasVoluntarias" in xbrl
    assert (
        z.read("MEMORIA.TXT")
        .decode("cp1252")
        .startswith("MEMORIA DE PYMES DEL EJERCICIO 2026")
    )


def test_efectivo_negativo_no_se_presenta(tmp_path, molde):
    shutil.copytree(molde, tmp_path / "sl")
    b = Bandeja(tmp_path / "sl")
    _sociedad(
        b, 2026, 30000, base_202_1p="1000"
    )  # paga un 202 sin extracto del banco: el efectivo sale negativo
    _completa(b)
    with pytest.raises(Incompleto, match="no pueden ser negativas"):
        preparar(b, 2026, tmp_path)


def test_lo_pegado_de_word_no_estropea_los_xml(sl):
    """El salto de línea de Word (U+000B) en el domicilio: ni el XBRL ni el DEPOSITO.XML se podían leer."""
    from facturas.deposito import xbrl, xml

    _completa(sl)
    d, _ = leer_datos(DATOS | {"domicilio": "Calle Inventada, 1\x0bBajo"})
    ca = cuentas(sl, 2026)
    assert "Calle Inventada, 1 Bajo" in "".join(ET.fromstring(xbrl(ca, d)).itertext()) and ET.fromstring(xml(ca, d)) is not None


def test_claves_sin_vacias(sl):
    _completa(sl)
    k = claves(cuentas(sl, 2026), leer_datos(DATOS)[0])
    assert all(v != "" for v in k.values()) and 8081208 not in k  # sin teléfono, no va


def test_pantalla(sl):
    from facturas.pantalla import servidor
    from test_usuarios import _pedir

    s = servidor(sl, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _pedir(s)
        v = pedir("GET", "/api/deposito/2026")[1]
        assert v["falta"] and len(v["memoria"]) == 13
        memoria = [[t, re.sub(r"\[[^\]]*\]", "dato", x)] for t, x in v["memoria"]]
        assert pedir("POST", "/api/deposito/2026/preparar", {})[0] == 409
        g = pedir(
            "POST",
            "/api/deposito/2026/guardar",
            {
                "version": v["version"],
                "datos": DATOS | {"basura": "x" * 5000},
                "memoria": memoria,
            },
        )[1]
        assert g["falta"] == [] and "basura" not in sl.hoja(2026)["deposito"]
        assert (
            pedir(
                "POST",
                "/api/deposito/2026/guardar",
                {"version": v["version"], "datos": DATOS, "memoria": memoria},
            )[0]
            == 409
        )  # versión vieja
        codigo, r = pedir("POST", "/api/deposito/2026/preparar", {})
        assert codigo == 409 and r["pendiente"] and not (sl.carpeta / "trimestres" / "4200700000001R20261.ZIP").exists()
        r = pedir("POST", "/api/deposito/2026/preparar", {"con_pendientes": True})[1]
        assert r["zip"] == "4200700000001R20261.ZIP" and len(r["huella"]) == 44
    finally:
        s.shutdown()
        s.server_close()


def test_el_primer_ejercicio_empieza_el_dia_de_la_constitucion(sl, tmp_path, molde):
    """El ejercicio en que se constituye la sociedad no empieza el 1 de enero: las fechas del XBRL llevaban siempre el año entero."""
    _completa(sl)
    x = zipfile.ZipFile(preparar(sl, 2026, tmp_path, con_pendientes=True)["zip"]).read("DEPOSITO.XBRL").decode()
    assert "<xbrli:startDate>2026-01-01</xbrli:startDate>" in x and "<xbrli:startDate>2025-01-01</xbrli:startDate>" in x  # constituida en 2020

    shutil.copytree(molde, tmp_path / "nueva")
    b = Bandeja(tmp_path / "nueva")
    _sociedad(b, 2026, 30000, constitucion="2026-02-01")
    Banco(b).meter("e.csv", "Fecha;Concepto;Importe;Saldo\n02/02/2026;OTRO;-1,00;9.998,00\n".encode())
    _completa(b)
    (tmp_path / "sale").mkdir()
    x = zipfile.ZipFile(preparar(b, 2026, tmp_path / "sale", con_pendientes=True)["zip"]).read("DEPOSITO.XBRL").decode()
    assert "<xbrli:startDate>2026-02-01</xbrli:startDate><xbrli:endDate>2026-12-31</xbrli:endDate>" in x and "2026-01-01" not in x
    assert ">2026-02-01</dgi-dat-inf:FinancialStatementsOpeningDate>" in x


def test_la_memoria_guardada_con_cifras_que_ya_no_son_no_se_deposita(sl, tmp_path):
    """La memoria final se guarda como texto, con sus cifras. Si después cambian las cuentas (una venta más), el depósito salía con el
    balance nuevo y la memoria vieja sin decir nada. Cada apartado se guarda con el borrador con que se escribió: lo que nadie ha tocado sigue
    al borrador de ahora, y de lo que ha escrito una persona se avisa de los importes que estaban en él, ya no están en el de ahora y siguen
    en el texto."""
    from facturas.cuentas_anuales import _e
    from facturas.pantalla import servidor
    from test_usuarios import _pedir

    def sin_huecos(memoria):
        return [[t, "Los de la actividad, sin más." if t.startswith("6.") else re.sub(r"\[[^\]]*\]", "dato", x)] for t, x in memoria]

    s = servidor(sl, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        pedir = _pedir(s)
        ya = {"con_pendientes": True}
        v = pedir("GET", "/api/deposito/2026")[1]
        g = pedir("POST", "/api/deposito/2026/guardar", {"version": v["version"], "datos": DATOS, "memoria": sin_huecos(v["memoria"])})[1]
        assert g["falta"] == [] and pedir("POST", "/api/deposito/2026/preparar", ya)[0] == 200
        assert "6. Activos financieros" in g["suyos"] and "3. Aplicación de resultados" not in g["suyos"]
        resultado, proveedores = cuentas(sl, 2026)["actual"]["49500"], cuentas(sl, 2026)["actual"]["32590"]

        hoja = sl.hoja(2026)  # llega una venta más de 2026: cambian el resultado, los clientes, el impuesto…
        hoja["ingresos"]["1"].append(hoja["ingresos"]["1"][0] | {"numero": "F2026-2", "base": "4000"})
        sl.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1})
        ahora = cuentas(sl, 2026)["actual"]
        assert ahora["49500"] > resultado and ahora["32590"] != proveedores

        v = pedir("GET", "/api/deposito/2026")[1]
        (falta,) = v["falta"]
        assert falta.startswith("La memoria guardada lleva cifras que las cuentas ya no dicen")
        assert f"«7. Pasivos financieros» dice {_e(proveedores)}" in falta and _e(ahora["32590"]) in falta
        assert "«6. Activos financieros»" not in falta  # ese apartado se escribió sin cifras: no hay nada viejo en él
        assert "«3. Aplicación" not in falta and _e(ahora["49500"]) in dict(v["memoria"])["3. Aplicación de resultados"]  # nadie lo había tocado: sigue a las cuentas
        # la pantalla guarda lo que tiene delante antes de preparar: lo que no se ha tocado sigue con su borrador de entonces
        g = pedir("POST", "/api/deposito/2026/guardar", {"version": v["version"], "datos": DATOS, "memoria": v["memoria"]})[1]
        assert g["falta"] == [falta]
        estado, r = pedir("POST", "/api/deposito/2026/preparar", ya)
        assert estado == 409 and r["error"] == falta
        with pytest.raises(Incompleto, match="cifras que las cuentas ya no dicen"):
            preparar(sl, 2026, tmp_path, con_pendientes=True)
        # corregidos esos apartados con las cifras de ahora, sale
        borrador = dict(cuentas(sl, 2026)["memoria"])
        corregida = sin_huecos([[t, borrador[t] if f"«{t}»" in falta else x] for t, x in g["memoria"]])
        g = pedir("POST", "/api/deposito/2026/guardar", {"version": g["version"], "datos": DATOS, "memoria": corregida})[1]
        assert g["falta"] == [] and pedir("POST", "/api/deposito/2026/preparar", ya)[0] == 200
    finally:
        s.shutdown()
        s.server_close()


def test_en_la_terminal_dice_lo_que_falta_por_mirar(sl, monkeypatch, capsys):
    """La orden hacía el depósito aunque en el año quedara algo por mirar, que en la pantalla se pregunta."""
    from facturas.__main__ import main

    _completa(sl)
    monkeypatch.setattr("sys.argv", ["facturas", "deposito", str(sl.carpeta), "2026"])
    with pytest.raises(SystemExit) as e:
        main()
    assert "No se ha preparado nada" in str(e.value.code) and "--con-pendientes" in str(e.value.code) and "Falta por mirar: " in capsys.readouterr().out
    assert not list((sl.carpeta / "trimestres").glob("*.ZIP"))
    monkeypatch.setattr("sys.argv", ["facturas", "deposito", str(sl.carpeta), "2026", "--con-pendientes"])
    main()
    assert "Certificación para firmar" in capsys.readouterr().out and len(list((sl.carpeta / "trimestres").glob("*.ZIP"))) == 1


def _certificacion(sl, tmp_path, **junta):
    """La certificación en PDF, como texto seguido, con esos datos de la junta."""
    import subprocess

    _completa(sl)
    hoja = sl.hoja(2026)
    sl.guardar_hoja(2026, hoja | {"deposito": DATOS | junta, "version": hoja["version"] + 1})
    r = preparar(sl, 2026, tmp_path, con_pendientes=True)
    return " ".join(subprocess.run(["pdftotext", "-layout", r["certificacion"], "-"], capture_output=True, text=True, check=True).stdout.split())


def test_la_certificacion_sale_lista_para_firmar(sl, tmp_path):
    """Salía en un PDF, que no se puede completar, con «[lugar]», «[fecha]», «[unanimidad / mayoría]», un párrafo de instrucciones entre corchetes y sin el cargo de quien certifica.
    Lo que lleva es lo de los arts. 97, 109, 112 y 366 del Reglamento del Registro Mercantil."""
    texto = _certificacion(sl, tmp_path)
    assert "[" not in texto and "]" not in texto
    for parte in ("Ana Pérez Gómez, que tiene el cargo de administrador único de Bar de Ejemplo, con NIF 00000001R, CERTIFICA:",
                  "Que el 15/06/2027, en Soria, se celebró la junta general de socios con carácter universal", "En el acta figuran el nombre y la firma de los asistentes",
                  "se aprobaron por unanimidad las cuentas anuales del ejercicio 2026", "artículo 2 del Plan General de Contabilidad de Pequeñas y Medianas Empresas",
                  "la aplicación del resultado del ejercicio", "identificadas con la huella digital SHA-256", "firmadas por todos los administradores: Pérez Gómez, Ana",
                  "no está obligada a auditar sus cuentas", "el acta la aprobó la propia junta al acabar la reunión, ese mismo día", "se expide esta certificación en Soria, el 16/06/2027", "Firma: Ana Pérez Gómez"):
        assert parte in texto, parte
    # convocada, por mayoría, con consejo y con el acta aprobada después
    texto = _certificacion(sl, tmp_path, junta="convocada", convocatoria="el 25/05/2027, por correo electrónico a cada socio.", asistencia="80", votos="mayoria", a_favor="65,5", acta="interventores",
                           convocatoria_texto="«Se convoca a los socios\na la junta general del 15/06/2027, a las 10:00.»", lista="anejo", acta_fecha="2027-06-20", expedida="2027-06-21",
                           cargo="secretario", presidente="Luis Inventado Mora")
    for parte in ("secretario del consejo de administración de Bar de Ejemplo, con NIF 00000001R, CERTIFICA, con el visto bueno de su presidente, Luis Inventado Mora:",
                  "Se convocó así: el 25/05/2027, por correo electrónico a cada socio. El texto de la convocatoria es este: «Se convoca a los socios a la junta general del 15/06/2027, a las 10:00.».",
                  "la lista de asistentes, que está en una hoja aparte, unida al acta: entre presentes y representados sumaban el 80 % del capital social", "por mayoría, con el voto a favor del 65,5 % del capital social",
                  "la aprobaron, el 20/06/2027, el presidente de la junta y dos socios interventores", "Visto bueno del presidente: Luis Inventado Mora"):
        assert parte in texto, parte
    # el socio único decide y puede certificar él (art. 109.3)
    texto = _certificacion(sl, tmp_path, junta="unico", cargo="socio", decidio="el")
    assert "el socio único de la sociedad, que ejerce las competencias de la junta general" in texto and "Ana Pérez Gómez, socio único de Bar de Ejemplo" in texto
    assert "decidió, personalmente, sobre la aprobación" in texto and "un acta que lleva su firma" in texto and "unanimidad" not in texto and "[" not in texto
    texto = _certificacion(sl, tmp_path, junta="unico", cargo="administrador", decidio="representante")  # art. 97.2: si lo decidió él o quien le representa
    assert "decidió, por medio de un representante, sobre la aprobación" in texto and "un acta que lleva la firma de este" in texto and "[" not in texto


def test_lo_que_falta_para_certificar_se_dice():
    sin = {k: "" for k in ("junta", "junta_fecha", "junta_lugar", "votos", "acta", "certifica", "cargo", "expedida", "auditoria")}
    falta = leer_datos(DATOS | sin, 2026)[1]
    assert falta == ["Quién aprobó las cuentas", "Día en que se aprobaron", "Municipio donde fue", "Quién certifica: nombre y apellidos (varios, con comas)", "Su cargo", "Día de la certificación",
                     "¿Se auditan sus cuentas?"]  # la convocatoria, los votos y el acta, según lo que se elija
    assert leer_datos(DATOS | {"junta": "convocada"}, 2026)[1] == ["Cómo se convocó: día y modo", "Texto de la convocatoria, entero", "La lista de asistentes está", "Capital que asistió (%)"]
    assert leer_datos(DATOS | {"junta": "unico"}, 2026)[1] == ["El socio único lo decidió"]
    # el texto de la convocatoria, con sus renglones y sin cortarlo a lo que cabe en una casilla
    larga = "Se convoca a los socios.  \r\n\r\n1. Aprobar las cuentas.\n2. " + "Otros asuntos. " * 30
    assert leer_datos(DATOS | {"junta": "convocada", "convocatoria_texto": larga}, 2026)[0]["convocatoria_texto"].splitlines()[:2] == ["Se convoca a los socios.", "1. Aprobar las cuentas."]
    assert len(leer_datos(DATOS | {"junta": "convocada", "convocatoria_texto": larga}, 2026)[0]["convocatoria_texto"]) > 400
    for cambio, dice in (({"junta_fecha": "2026-12-30", "expedida": "2026-12-31"}, "se aprueban después de acabar el año"), ({"expedida": "2027-06-01"}, "después de aprobarse el acta"),
                         ({"acta": "interventores", "acta_fecha": "2027-07-30", "expedida": "2027-07-31"}, "quince días"), ({"cargo": "socio"}, "el socio único solo certifica"),
                         ({"auditoria": "si"}, "informe del auditor"), ({"votos": "mayoria", "a_favor": "165"}, "un número hasta 100")):
        (x,) = leer_datos(DATOS | cambio, 2026)[1]
        assert dice in x, (cambio, x)
    # lo que no hace falta por lo elegido no se guarda: una junta universal no se convoca
    assert leer_datos(DATOS | {"convocatoria": "por carta", "presidente": "Luis"}, 2026)[0]["convocatoria"] == ""


def test_la_memoria_recoge_los_datos_que_se_acaban_de_escribir(sl):
    """Al guardar los datos del depósito se congelaba el texto de antes: seguía diciendo «con domicilio en [completar]», «CNAE [completar]» y «personas empleadas: [completar]», y
    la pantalla decía «Guardado: no falta nada»."""
    from facturas import contable
    from facturas.deposito import huecos

    v = contable.deposito(sl, 2026)
    assert "1. Actividad de la empresa" in huecos(v["memoria"])
    contable.guardar_deposito(sl, 2026, {"version": v["version"], "datos": DATOS, "memoria": v["memoria"]})  # la memoria, como venía
    v = contable.deposito(sl, 2026)
    memoria = dict(v["memoria"])
    assert "Calle Inventada, 1, 42001, Soria" in memoria["1. Actividad de la empresa"] and "(CNAE 5630)" in memoria["1. Actividad de la empresa"]
    assert memoria["13. Otra información"] == "Número medio de personas empleadas: 0 con contrato fijo y 0 no fijo. Período medio de pago a proveedores: 30 días."
    (falta,) = v["falta"]  # lo que queda entre corchetes también falta, y se dice dónde
    assert falta.startswith("Memoria: hay algo entre corchetes") and "«8. Fondos propios»" in falta and "«1. Actividad" not in falta and v["suyos"] == []
    # lo que escribe una persona se queda, y si lo vuelve a dejar como el borrador, sigue otra vez a las cuentas
    contable.guardar_deposito(sl, 2026, {"version": v["version"], "datos": DATOS, "memoria": [["8. Fondos propios", "Capital de 3.000 €, en 3.000 participaciones de 1 €."]]})
    v = contable.deposito(sl, 2026)
    assert v["suyos"] == ["8. Fondos propios"] and dict(v["memoria"])["8. Fondos propios"].startswith("Capital de 3.000 €") and "«8. Fondos" not in v["falta"][0]
    contable.guardar_deposito(sl, 2026, {"version": v["version"], "datos": DATOS, "memoria": [["8. Fondos propios", dict(v["borrador"])["8. Fondos propios"]]]})
    assert contable.deposito(sl, 2026)["suyos"] == []
