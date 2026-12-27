"""Los ficheros del 303, 130, 111 y 115 con los diseños de registro de la AEAT, y su comprobación con el servicio de validación."""

import json
import shutil
import sys
from pathlib import Path
from urllib.parse import unquote_to_bytes

import pytest

from facturas import ficheros_aeat as F
from facturas.bandeja import Bandeja
from facturas.cuentas import ficheros, guardar_terceros, preparar
from medicion.casos import CASOS, _modulo

sys.path.insert(0, str(CASOS))
IBAN = "ES9121000418450200051332"  # el de ejemplo de los bancos


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("bar")
    _modulo("bar").crear(m)
    return m


@pytest.fixture
def b(tmp_path, molde):
    b = Bandeja(shutil.copytree(molde, tmp_path / "bar"))
    guardar_terceros(
        b,
        b.terceros["version"],
        {},
        {"nombre": "Inventado Gómez, Luis", "telefono": "", "contacto": ""},
    )
    return b


def test_los_disenos_son_continuos():
    for f in (Path(F.__file__).parent / "datos" / "aeat").glob("*.json"):
        d = json.loads(f.read_text())
        for p in d["paginas"][1:]:
            pos = 1
            for c in p["campos"]:
                assert int(c["pos"]) == pos, (f.name, p["hoja"], c["n"])
                pos += int(c["lon"])
            assert pos - 1 == p["total"], (f.name, p["hoja"])
    casillas = {
        c["n"]: c["casilla"] for c in F.diseño("130", 2026)["paginas"][1]["campos"]
    }
    assert [casillas[n] for n in (12, 14, 15, 18, 30)] == [
        "01",
        "03",
        "04",
        "07",
        "19",
    ]  # la casilla va delante en el 130
    assert (
        F.diseño("303", 2026)["fuente"] == "DR303e26.xlsx"
        and F.diseño("303", 2027)["fuente"] == "DR303e27.xlsx"
    )
    with pytest.raises(F.NoSeHace):
        F.diseño("303", 2020)


def test_cada_casilla_en_su_sitio(b):
    for t in (1, 2, 3, 4):
        hechos, problemas = F.hacer(b, 2026, t)
        assert not problemas and set(hechos) == {"303", "130", "111", "115"}
        p = preparar(b, 2026, t)
        iva, irpf = p["modelos"][t - 1]
        for modelo, m in (("303", iva), ("130", irpf)):
            texto = hechos[modelo]
            assert texto.startswith(
                f"<T{modelo}02026{t}T0000><AUX>"
            ) and texto.endswith(f"</T{modelo}02026{t}T0000>")
            texto.encode("iso-8859-15")
            campos, casillas = F.leer(texto, modelo, 2026)
            assert {
                k: v
                for k, v in m.items()
                if k.isdigit() and abs(v - casillas.get(k, 0)) > 0.005
            } == {}
        campos, casillas = F.leer(hechos["303"], "303", 2026)
        assert (
            casillas["64"] == casillas["66"] == iva["46"]
            and casillas["65"] == 100
            and casillas["69"] == casillas["71"] == iva["71"]
        )
        assert campos["DP30301", 6] == (
            "I" if iva["71"] > 0 else "C" if iva["71"] < 0 else "N"
        )
        assert campos["DP30301", 7] == b.negocio["nif"] and campos["DP30301", 8].rstrip() == "INVENTADO GOMEZ LUIS"
        assert [campos["DP30301", n] for n in (33, 39, 42)] == ["00400", "01000", "02100"]  # los tipos, fijos en el diseño
        # banderas: régimen general solo, sin caja, prorrata ni SII; en el 4T, sin exonerar del 390
        banderas = "".join(
            campos["DP30301", n]
            for n in (11, 12, 13, 14, 15, 16, 17, 18, 19, 22, 23, 24, 25)
        )
        assert banderas == ("2232222222200" if t == 4 else "2232222222000")
        campos, _ = F.leer(hechos["130"], "130", 2026)
        assert (
            campos["DR 13001", 8].rstrip() == "INVENTADO GOMEZ"
            and campos["DR 13001", 9].rstrip() == "LUIS"
        )
        assert campos["DR 13001", 6] == (
            "I" if irpf["19"] > 0 else "B" if irpf["19"] < 0 and t < 4 else "N"
        )
        for n, m, _ in p["retenciones"]:
            modelo = n[:3]
            campos, _ = F.leer(hechos[modelo], modelo, 2026)
            pagina = next(k[0] for k in campos if k[1] == 12)
            ultimo = 41 if modelo == "111" else 16
            assert (
                int(campos[pagina, ultimo]) / 100
                == m["30" if modelo == "111" else "05"]
                and int(campos[pagina, 12]) == m["01"]
            )


def test_domiciliar_devolver_y_lo_que_no_se_hace(b):
    hechos, _ = F.hacer(b, 2026, 2, {"domiciliar": True, "iban": IBAN})
    campos, _ = F.leer(hechos["303"], "303", 2026)
    assert (
        campos["DP30301", 6] == "U"
        and campos["DP303DID", 6].rstrip() == IBAN
        and campos["DP303DID", 11] == "0"
    )
    campos, _ = F.leer(hechos["115"], "115", 2026)
    assert campos["DR 11501", 6] == "U" and campos["DR 11501", 19].rstrip() == IBAN
    assert any(
        "IBAN" in x
        for x in F.hacer(b, 2026, 2, {"domiciliar": True, "iban": "ES0000"})[1]
    )
    # el 4T del bar sale a compensar; con devolución, «D» y la cuenta
    hechos, _ = F.hacer(b, 2026, 4, {"devolver": True, "iban": IBAN})
    campos, casillas = F.leer(hechos["303"], "303", 2026)
    assert (
        casillas["71"] < 0
        and campos["DP30301", 6] == "D"
        and campos["DP303DID", 6].rstrip() == IBAN
    )
    assert any(
        "devolución" in x
        for x in F.hacer(b, 2026, 2, {"devolver": True, "iban": IBAN})[1]
    )
    # una persona sin «Apellidos, Nombre»: no se puede identificar
    guardar_terceros(
        b,
        b.terceros["version"],
        {},
        {"nombre": "Luis Inventado", "telefono": "", "contacto": ""},
    )
    assert (
        F.hacer(b, 2026, 1) == ({}, [F.hacer(b, 2026, 1)[1][0]])
        and "Apellidos, Nombre" in F.hacer(b, 2026, 1)[1][0]
    )
    # un importe negativo en una casilla que no lo admite no se escribe
    with pytest.raises(F.NoSeHace):
        F.pagina(F.diseño("130", 2026)["paginas"][1], casillas={"01": -5})


def test_303_del_registro_de_devolucion_mensual(tmp_path):
    """En el registro de devolución mensual el cálculo da por pedida la devolución de cada mes (lo negativo no pasa al siguiente): el
    fichero de un mes negativo no puede salir «a compensar» (antes salía con «C» al preparar el trimestre, y lo compensado no aparecía
    en el mes siguiente). Sin la cuenta no se hace, y se dice; con ella, «D» en los meses negativos y los demás como siempre."""
    m = tmp_path / "normal"
    _modulo("normal").crear(m)
    b = Bandeja(m)
    hoja = b.hoja(2026)
    b.guardar_hoja(2026, hoja | {"datos": hoja["datos"] | {"sii": "1", "sii_motivo": "redeme"}, "version": hoja["version"] + 1})
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Inventado, Normal", "telefono": "600000000", "contacto": "Normal"})
    meses = {per: iva for per, _, iva in preparar(b, 2026, 1)["meses_303"]}
    assert meses["01"]["71"] < 0 and meses["02"]["110"] == 0 and meses["03"]["71"] > 0  # lo de enero no pasa a febrero
    hechos, problemas = F.hacer(b, 2026, 1)
    assert sorted(k for k in hechos if k.startswith("303")) == ["303:02", "303:03"]
    assert sum("303 de 01: Registro de devolución mensual" in x and "1T2026 --devolver IBAN" in x for x in problemas) == 1
    hechos, problemas = F.hacer(b, 2026, 1, {"devolver": True, "iban": IBAN})
    tipos = {}
    for k in ("303:01", "303:02", "303:03"):
        campos, _ = F.leer(hechos[k], "303", 2026)
        tipos[k] = (campos["DP30301", 6], campos["DP30301", 12], campos["DP303DID", 6].strip())
    assert tipos == {"303:01": ("D", "1", IBAN), "303:02": ("N", "1", ""), "303:03": ("I", "1", "")}
    assert not any("devolución" in x for x in problemas)
    # al preparar el trimestre no se queda en la carpeta un fichero de enero «a compensar»
    _, escritos = ficheros(b, 2026, 1)
    assert not any(f.name == "2026_01_303.txt" for f in escritos) and any(f.name == "2026_02_303.txt" for f in escritos)


def test_lo_ya_presentado_se_avisa(b):
    from facturas.cuentas import presentar

    presentar(b, 2026, 1)
    hechos, problemas = F.hacer(b, 2026, 1)
    assert hechos and "ya está presentado" in problemas[0]
    assert not any("ya está presentado" in x for x in F.hacer(b, 2026, 2)[1])


def test_al_preparar_el_trimestre(b):
    p, hechos = ficheros(b, 2026, 2)
    nombres = {f.name for f in hechos}
    assert {
        "2026_2T_303.txt",
        "2026_2T_130.txt",
        "2026_2T_111.txt",
        "2026_2T_115.txt",
    } <= nombres and p["problemas_aeat"] == []
    f = b.carpeta / "trimestres" / "2026_2T_303.txt"
    assert f.stat().st_mode & 0o777 == 0o600 and b"\n" not in f.read_bytes()


def test_validar(b):
    import base64

    texto = F.hacer(b, 2026, 2)[0]["303"]
    enviado = {}

    class Respuesta:
        def __init__(self, cuerpo):
            self.cuerpo = cuerpo

        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def read(self):
            return self.cuerpo

    def abrir(pedido, timeout):
        enviado["url"], enviado["tipo"], enviado["cuerpo"] = pedido.full_url, pedido.headers["Content-type"], pedido.data
        pdf = base64.b64encode(b"%PDF-1.4 borrador").decode()
        return Respuesta(json.dumps({"RESPUESTA": {"AVISOS": ["7113 - AVISO: algo"], "PDF": [pdf[:10], pdf[10:]]}}).encode())

    assert F.validar(texto, "303", 2026, "2T", abrir) == (True, b"%PDF-1.4 borrador", ["7113 - AVISO: algo"])
    assert enviado["url"] == "https://prewww2.aeat.es/wlpl/PFTW-PICW/ServValiDos" and enviado["tipo"] == "application/json;charset=UTF-8"
    assert json.loads(enviado["cuerpo"].decode("utf-8")) == {"MODELO": "303", "EJERCICIO": "2026", "PERIODO": "2T", "IDI": "ES", "F01": texto}
    errores = {"respuesta": {"errores": ["E00 - Error. Código de error: E00000000000C"]}}
    assert F.validar(texto, "303", 2026, "2T", lambda p, timeout: Respuesta(json.dumps(errores).encode())) == (False, None, errores["respuesta"]["errores"])
    assert F.validar(texto, "303", 2026, "2T", lambda p, timeout: Respuesta("<html><b>Opción</b> no disponible</html>".encode("iso-8859-15")))[2] == [
        "Opción no disponible"]


def test_modulos_y_sociedad(tmp_path):
    d = tmp_path / "sociedad"
    _modulo("sociedad").crear(d)
    b = Bandeja(d)
    hechos, problemas = F.hacer(b, 2026, 2)
    assert not problemas and "130" not in hechos and "303" in hechos  # una sociedad: sin 130, y su nombre tal cual
    campos, _ = F.leer(hechos["303"], "303", 2026)
    assert campos["DP30301", 8].rstrip() == F._letras(b.negocio["nombre"], 80).rstrip()


def test_131_de_modulos(tmp_path):
    """El bar en módulos (perfil `modulos_bar`, alta el 1 de abril): el 131 con su página de la actividad; el 303 simplificado, aún no."""
    d = tmp_path / "modulos"
    _modulo("modulos_bar").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    hechos, problemas = F.hacer(b, 2026, 2)
    assert "131" in hechos and "303" in hechos and "130" not in hechos
    campos, casillas = F.leer(hechos["131"], "131", 2026)
    t = {pagina: {n: v for (p, n), v in campos.items() if p == pagina} for pagina in ("Pág. 1", "DPA", "DID")}
    esperado = json.loads((CASOS / "modulos_bar" / "esperado.json").read_text())
    # la rebaja por empleo del pago fraccionado va solo por la tabla (0,10 × 1.643,93 = 164,39): así lo calcula el formulario
    assert casillas["01"] == 9484.02 and casillas["13"] == casillas["15"] and int(t["DPA"][56]) == 16439
    assert t["Pág. 1"][13] == "6732" and t["Pág. 1"][15] == "00300"  # epígrafe 673.2; 3 % con un asalariado
    assert t["Pág. 1"][56] == "1"  # beneficio del año anterior hasta 9.000 €: la rebaja del art. 110.3.c
    # la actividad: horas de un asalariado y del titular a jornada completa, 6 mesas de cuatro, los módulos en el orden de la Orden
    assert (t["DPA"][23], t["DPA"][26], t["DPA"][31], t["DPA"][34], t["DPA"][35]) == ("0001800", "1800", "1800", "04", "0006")
    assert t["DPA"][42] == "0000000100" and t["DPA"][46] == "0000001000"  # 1 persona asalariada; 10 kW
    assert (t["DPA"][59], t["DPA"][62], t["DPA"][10], t["DPA"][65]) == ("0090", "0080", "2026", "91")  # pequeña, inicio, alta, días
    # lo que el formulario obliga a contestar: sin Ceuta ni Melilla, un solo local, ningún vehículo y más de 5.000 habitantes
    assert (t["DPA"][11], t["DPA"][12], t["DPA"][13], t["DPA"][16], t["DPA"][17]) == ("2", "1", "00", "0", "3")
    assert t["DID"][5].strip() == ""
    assert esperado  # el cálculo del 131 lo vigila `medicion.casos`; aquí, que el fichero lleve lo calculado


def test_131_con_el_prestamo_de_la_vivienda(tmp_path):
    """La rebaja de la vivienda va con su marca, lo rebajado antes en el año y, sin ningún dato-base, lo que hace falta para el límite."""
    d = tmp_path / "modulos"
    _modulo("modulos_bar").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    h = b.hoja(2026)
    h["datos"]["vivienda"] = "si"
    b.guardar_hoja(2026, h)
    campos, casillas = F.leer(F.hacer(b, 2026, 3)[0]["131"], "131", 2026)
    # la 01 es 9.484,02: el 0,5 %, 47,42; el 2T (el del alta) ya rebajó otro tanto
    assert casillas["12"] == 47.42 and casillas["13"] == round(casillas["10"] - 47.42, 2)
    assert campos["Pág. 1", 61] == "X" and int(campos["Pág. 1", 62]) == 4742
    h = b.hoja(2026)
    h["modulos"] |= {"sin_datos_base": "si", "enero": {}, "media": {}}
    h["ingresos"] |= {t: [dict.fromkeys(("numero", "hasta", "nif", "nombre", "cuota", "retencion"), "") | {"fecha": f, "base": n, "tipo": "10"}]
                      for t, f, n in (("2", "2026-06-30", "9000"), ("3", "2026-09-30", "10000"))}
    b.guardar_hoja(2026, h)
    campos, casillas = F.leer(F.hacer(b, 2026, 3)[0]["131"], "131", 2026)
    # 10.000 × 2 % = 200, menos la rebaja por beneficio bajo (100): la de la vivienda, otros 200, se queda en lo que falta para cero
    assert casillas["04"] == 200 and casillas["10"] == 100 and casillas["12"] == 100 and campos["Pág. 1", 61] == "X"
    # lo del primer trimestre con actividad, sus días y los del año: del 1 de abril al 31 de diciembre
    assert (int(campos["Pág. 1", 38]), campos["Pág. 1", 39], campos["Pág. 1", 40]) == (900000, "091", "275")


def test_131_con_el_año_en_que_empezo_y_mas_dias_de_la_cuenta(tmp_path):
    """Con el «Año en que empezó la actividad» escrito el fichero no se hacía («2026.0» no es un año). De temporada, con más de 180 días el año anterior, no hay
    fichero que los formularios admitan: se dice."""
    d = tmp_path / "modulos"
    _modulo("modulos_bar").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    h = b.hoja(2026)
    h["modulos"] |= {"inicio": "2025"}
    b.guardar_hoja(2026, h)
    campos, _ = F.leer(F.hacer(b, 2026, 3)[0]["131"], "131", 2026)
    assert campos["DPA", 10] == "2025" and campos["DPA", 62] == "0090"  # el segundo año, el 0,90
    h = b.hoja(2026)
    h["modulos"] |= {"alta": "", "inicio": "", "temporada": "120", "dias_antes": "200", "dias2": "30", "dias3": "90"}
    b.guardar_hoja(2026, h)
    hechos, problemas = F.hacer(b, 2026, 3)
    assert "131" not in hechos and "303" not in hechos and sum("más de 180 días" in x for x in problemas) == 2


def test_las_horas_de_quien_repara(tmp_path):
    """653.2: el IVA solo cuenta al personal de la reparación, y las horas de la página 02 tienen que dar esas personas: las de los asalariados y, si no llegan,
    las del titular."""
    from facturas import modulos

    a = modulos.actividad(2026, "653.2")
    def horas(asalariado, sin_sueldo, repara):
        cuenta = {"personal asalariado": asalariado, "personal no asalariado": sin_sueldo, "personal empleado reparacion": repara}
        campos, aviso = F._personal(a, {}, cuenta, None)
        return int(campos[97]), int(campos[101]), int(campos[103]), bool(aviso)
    assert horas(1, 1, 1) == (1800, 0, 0, True) and horas(1, 1, 1.5) == (1800, 900, 0, True) and horas(0, 1, 1) == (0, 1800, 0, False)
    assert horas(1, 1, 2) == (1800, 1800, 0, False)
    with pytest.raises(F.NoSeHace, match="más personal en la reparación"):
        horas(0, 1, 3)


def test_131_con_horas_y_mesas(tmp_path):
    """Las horas escritas van tal cual a la página de la actividad, y las mesas por capacidad, en sus pares; si no cuadran con las
    unidades, aviso de «Antes de presentar»."""
    from facturas.cuentas import preparar as prep

    d = tmp_path / "modulos"
    _modulo("modulos_bar").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    h = b.hoja(2026)
    h["modulos"] |= {"horas_titular": "1800", "horas_conyuge": "900", "titular_discapacidad": "", "mesas_capacidad": "5x4, 2x2"}
    b.guardar_hoja(2026, h)
    hechos, _ = F.hacer(b, 2026, 2)
    campos, _ = F.leer(hechos["131"], "131", 2026)
    dpa = {n: v for (p, n), v in campos.items() if p == "DPA"}
    assert (dpa[31], dpa[32], dpa[33]) == ("1800", "0900", "0000000")
    assert (dpa[34], dpa[35], dpa[36], dpa[37]) == ("04", "0005", "02", "0002")
    avisos = [t for g, t in prep(b, 2026, 2)["avisos"] if g == "antes"]
    assert any("no asalariado son 1,25 personas" in t for t in avisos)  # el perfil dice 1 a 1 de enero
    assert not any("mesas por capacidad" in t for t in avisos)  # 5 de cuatro y 2 de dos: 6, las mismas


def test_303_del_regimen_simplificado(tmp_path):
    """El bar en módulos con IVA simplificado: página 02 con sus módulos, la cuota devengada y el ingreso a cuenta del 2 % (2T), o la
    liquidación del año con la cuota mínima y las mesas por sus días (4T); página 01, «solo régimen simplificado»; 64 = 46 + 58."""
    d = tmp_path / "modulos"
    _modulo("modulos_bar").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    for t, esperado in ((2, {38: "00000000000647660", 41: "00200", 42: "00000000000012953", 91: "91", 106: "0006"}),
                        (4, {38: "00000000000486191", 46: "00600", 48: "00000000000029171", 49: "00000000000184329", 106: "0006", 107: "275"})):
        hechos, _ = F.hacer(b, 2026, t)
        campos, casillas = F.leer(hechos["303"], "303", 2026)
        p02 = {n: v for (p, n), v in campos.items() if p == "DP30302"}
        assert campos["DP30301", 13] == "1" and casillas["64"] == round(casillas.get("46", 0) + casillas["58"], 2)
        assert {n: p02[n] for n in esperado} == esperado, t
        assert p02[22] == "6732" and p02[24] in ("0000000200", "0000000150")  # personal empleado: 2 a 1 de enero, 1,5 de media


def test_390_cada_casilla_en_su_sitio(b):
    """El resumen anual del IVA del bar: lo que se lee del fichero con el diseño de la AEAT es lo calculado, la identificación va en su
    sitio y las casillas que el diseño repite (la 84, en el apartado de varios territorios) no se escriben dos veces."""
    from facturas.cuentas import anual, ficheros_anual

    texto, problemas = F.hacer_anual(b, 2026)
    assert texto.startswith("<T390020260A0000><AUX>") and texto.endswith("</T390020260A0000>")
    d = F.diseño("390", 2026)
    paginas = [p for p in d["paginas"] if p["hoja"] in ("Pág. 1", "Pág. 2", "Pág. 2 bis", "Pág. 3", "Pág. 4", "Pág. 6", "Pág. 7")]
    assert len(texto) == 328 + sum(p["total"] for p in paginas) + 18
    assert texto.encode("iso-8859-15")  # solo letras que la AEAT admite
    campos, casillas = F.leer(texto, "390", 2026)
    m = anual(b, 2026)["390"]
    assert m["47"] and m["64"] and m["108"]
    for k, v in m.items():  # todo lo calculado está en el fichero, y nada más
        if k.isdigit() and k not in ("84", "115", "116"):
            assert casillas[k] == v, k
    assert not [k for k, v in casillas.items() if v and k not in ("84", "115", "116") and m.get(k, 0) != v]
    p6 = {n: v for (h, n), v in campos.items() if h == "Pág. 6"}
    assert int(p6[7]) / 100 == m["84"] and int(p6[18]) == 0 and int(p6[12]) == 0  # apartado 7; el 8 (varios territorios), vacío
    p1 = {n: v.rstrip() for (h, n), v in campos.items() if h == "Pág. 1"}
    assert (p1[7], p1[8], p1[9], p1[10]) == (b.negocio["nif"], "INVENTADO GOMEZ", "LUIS", "2026")
    assert (p1[12], p1[13], p1[19], p1[20], p1[21], p1[22], p1[23]) == ("0", "0", "2", "2", "2", "2", "0")  # ni REDEME, ni grupo, ni concurso, ni caja
    assert (p1[26], p1[27], p1[28], p1[44]) == ("OTROS CAFES Y BARES", "A03", "6732", "1")  # actividad, clave, epígrafe y «presenta el 347»
    assert any("sin marcar como presentados" in x for x in problemas)
    # se pidió la devolución en el último 303: lo negativo va en la 98 y no en la 97
    assert m["97"] == 3 and m["98"] == 0
    _, devuelto = F.leer(F.hacer_anual(b, 2026, {"devolver": True})[0], "390", 2026)
    assert (devuelto["97"], devuelto["98"], devuelto["86"]) == (0, 3, casillas["86"])
    # al preparar el año se escribe junto al Excel
    a, _ = ficheros_anual(b, 2026)
    assert a["fichero_390"].name == "2026_0A_390.txt" and a["fichero_390"].read_bytes().decode("iso-8859-15") == texto
    assert a["problemas_aeat"] == problemas


def test_390_quien_no_lo_presenta_y_el_303_que_lleva_su_resumen(tmp_path):
    """En recargo de equivalencia, en el régimen simplificado y quien solo alquila inmuebles urbanos no presentan el 390 (instrucciones
    del 390): no hay fichero y se dice por qué. Los dos últimos dan el resumen del año en el 303 del 4.º trimestre: marca de exonerado
    y página 04 con su actividad y el volumen de operaciones."""
    d = tmp_path / "recargo"
    _modulo("recargo").crear(d)
    assert F.hacer_anual(Bandeja(d), 2026) == (None, ["390: en recargo de equivalencia no se presenta."])

    d = tmp_path / "modulos"
    _modulo("modulos_bar").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    texto, problemas = F.hacer_anual(b, 2026)
    assert texto is None and "régimen simplificado" in problemas[0]
    campos, _ = F.leer(F.hacer(b, 2026, 3)[0]["303"], "303", 2026)
    assert campos["DP30301", 23] == "0" and ("DP30304", 6) not in campos  # antes del último trimestre no se dice nada
    hechos, problemas = F.hacer(b, 2026, 4)
    campos, casillas = F.leer(hechos["303"], "303", 2026)
    assert (campos["DP30301", 13], campos["DP30301", 23], campos["DP30301", 24]) == ("1", "1", "2")  # solo simplificado, exonerado, sin volumen
    # la tributación por territorios va vacía: con el 100 % del Estado, la AEAT no la admite rellena (E040192)
    assert (campos["DP30304", 6], campos["DP30304", 7], campos["DP30304", 18], campos["DP30304", 23]) == ("A03", "6732", "X", "00000")
    assert any("no hay ventas escritas" in x for x in problemas)  # el volumen son las ventas del año: sin escribirlas, se avisa
    h = b.hoja(2026)
    h["ingresos"]["4"] = [{"fecha": "2026-12-31", "numero": "", "hasta": "", "nif": "", "nombre": "Ventas del año", "base": "60000", "tipo": "10",
                           "cuota": "", "retencion": ""}]
    b.guardar_hoja(2026, h)
    hechos, problemas = F.hacer(b, 2026, 4)
    campos, casillas = F.leer(hechos["303"], "303", 2026)
    assert campos["DP30301", 24] == "1" and casillas["86"] == casillas["88"] == 60000 and not any("ventas escritas" in x for x in problemas)

    # quien solo alquila un local (epígrafe 861.2, clave A01): régimen general, sin 390
    d = tmp_path / "alquiler"
    _modulo("profesional").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventada Ruiz, Ana", "telefono": "", "contacto": ""})
    h = b.hoja(2026)
    h["datos"] |= {"epigrafe": "861.2", "actividad": "A01"}
    b.guardar_hoja(2026, h)
    texto, problemas = F.hacer_anual(b, 2026)
    assert texto is None and "solo alquila inmuebles urbanos" in problemas[0]
    from facturas.cuentas import anual

    a = anual(b, 2026)
    assert any("Solo alquiler de inmuebles urbanos" in x for x in a["avisos"])
    campos, casillas = F.leer(F.hacer(b, 2026, 4)[0]["303"], "303", 2026)
    assert (campos["DP30301", 13], campos["DP30301", 23], campos["DP30301", 24]) == ("3", "1", "1")
    assert (campos["DP30304", 6], campos["DP30304", 7]) == ("A01", "8612") and casillas["80"] == a["390"]["99"] and casillas["88"] == a["390"]["108"] > 0
    assert campos["DP30301", 23] == "1" and ("DP30304", 6) not in F.leer(F.hacer(b, 2026, 3)[0]["303"], "303", 2026)[0]


def test_390_de_una_sociedad_y_con_prorrata(tmp_path):
    """Una sociedad: la razón social y, si están escritos, el representante legal (si no, se avisa). Con prorrata, el apartado 12 con el
    tipo y el porcentaje definitivo."""
    d = tmp_path / "sociedad"
    _modulo("sociedad").crear(d)
    b = Bandeja(d)
    texto, problemas = F.hacer_anual(b, 2026)
    campos, _ = F.leer(texto, "390", 2026)
    assert campos["Pág. 1", 8].rstrip() == F._letras(b.negocio["nombre"], 60).rstrip() and not campos["Pág. 1", 9].strip()
    assert any("representante legal" in x for x in problemas) and not campos["Pág. 1", 59].strip()
    guardar_terceros(b, b.terceros["version"], {}, {"representante": "Ana Inventada Ruiz", "nif_representante": "00000001-R"})
    texto, problemas = F.hacer_anual(b, 2026)
    campos, _ = F.leer(texto, "390", 2026)
    assert (campos["Pág. 1", 59].rstrip(), campos["Pág. 1", 60]) == ("ANA INVENTADA RUIZ", "00000001R")
    assert not any("representante" in x for x in problemas)

    d = tmp_path / "prorrata"
    _modulo("prorrata").crear(d)
    b = Bandeja(d)
    quien = {"nombre": "Inventada Sanz, Eva", "telefono": "", "contacto": ""}
    guardar_terceros(b, b.terceros["version"], {}, quien)
    # sin el CNAE de la actividad la sede no importa el 390 de quien tiene prorrata (PAR030): no se hace, y se dice dónde escribirlo
    texto, problemas = F.hacer_anual(b, 2026)
    assert texto is None and "CNAE" in problemas[-1] and "Quién declara" in problemas[-1]
    guardar_terceros(b, b.terceros["version"], {}, quien | {"cnae": "86.21"})
    texto, problemas = F.hacer_anual(b, 2026)
    campos, casillas = F.leer(texto, "390", 2026)
    p7 = {n: v for (h, n), v in campos.items() if h == "Pág. 7"}
    assert (int(p7[19]) / 100, int(p7[20]) / 100, p7[21], p7[22]) == (50000, 30000, "G", "06000")  # 115, 116, prorrata general del 60 %
    assert int(p7[25]) == 0 and not p7[27].strip()  # las otras cuatro actividades, vacías
    assert p7[18] == "8621"


def test_lo_que_ya_no_corresponde_no_se_queda_en_la_carpeta(b, monkeypatch):
    """Un fichero para la sede de una preparación anterior, de un modelo que ahora no sale (cambió el régimen, ya no hay retenciones),
    se quita y se dice: con datos viejos y su nombre de siempre, se importaría en la sede por error. Sin haber mirado nada (versión
    caducada, falta el nombre ante Hacienda) no se toca lo que hay."""
    from facturas import version

    trimestres = b.carpeta / "trimestres"
    antes = {f.name for _, f in F.escribir(b, 2026, 3)[0]}
    assert "2026_3T_303.txt" in antes and "2026_3T_130.txt" in antes
    f390, _ = F.escribir_anual(b, 2026)
    assert f390.name == "2026_0A_390.txt"
    otro = trimestres / "2026_2T_303.txt"  # lo de otro trimestre no se toca
    otro.write_text("de otro trimestre")

    with monkeypatch.context() as m:  # caducada: no saca nada, y tampoco quita
        m.setattr(version, "FECHA", "2020-01-01")
        hechos, problemas = F.escribir(b, 2026, 3)
        assert not hechos and "caducó" in problemas[0] and len(problemas) == 1 and (trimestres / "2026_3T_303.txt").exists()
        assert F.escribir_anual(b, 2026)[0] is None and f390.exists()

    h = b.hoja(2026)
    h["datos"] |= {"regimen_iva": "recargo"}  # en recargo de equivalencia no hay 303 ni 390
    b.guardar_hoja(2026, h)
    hechos, problemas = F.escribir(b, 2026, 3)
    assert "2026_3T_303.txt" not in {f.name for _, f in hechos} and not (trimestres / "2026_3T_303.txt").exists()
    assert any("Se ha quitado de la carpeta 2026_3T_303.txt, de una preparación anterior" in x for x in problemas)
    assert (trimestres / "2026_3T_130.txt").exists() and otro.read_text() == "de otro trimestre"
    assert not any("quitado" in x for x in F.escribir(b, 2026, 3)[1])  # ya no queda nada que quitar
    fichero, problemas = F.escribir_anual(b, 2026)
    assert fichero is None and not f390.exists() and any("Se ha quitado de la carpeta 2026_0A_390.txt" in x for x in problemas)


@pytest.mark.parametrize("año", [2026, 2027])
def test_cada_año_con_su_diseño(b, año):
    """El de 2027 tiene más campos: la marca de «sin actividad» del de 2026 caía encima del resultado (71), que salía en blanco."""
    h = b.hoja(año)
    h["datos"] |= {"sii": "1"}
    h["ingresos"] = {"1": [{"fecha": f"{año}-02-10", "numero": "V-1", "hasta": "", "nif": "", "nombre": "Cliente", "base": "1000", "tipo": "21", "cuota": "", "retencion": ""}]}
    h["otros"] = {}
    b.guardar_hoja(año, h)
    for x in b.todas():  # solo la venta: enero y marzo, sin actividad
        b.decidir(x["id"], "apartada")
    d = {c["n"]: c["desc"] for c in next(p for p in F.diseño("303", año)["paginas"] if p["hoja"] == "DP30303")["campos"]}
    hechos, _ = F.hacer(b, año, 1)
    for mes, resultado in (("01", 0), ("02", 210), ("03", 0)):
        campos, casillas = F.leer(hechos[f"303:{mes}"], "303", año)
        assert casillas.get("71", 0) == casillas.get("69", 0) == resultado, mes
        assert {d[n] for (hoja, n), v in campos.items() if hoja == "DP30303" and v.strip() == "X"} == (set() if resultado else {"Declaración Sin actividad"}), mes
        # lo de las gasolinas, en el mensual: en 2026, desde febrero
        assert campos["DP30301", 25] == ("0" if (año, mes) == (2026, "01") else "2")
    with pytest.raises(F.NoSeHace, match="no es un número"):
        F.pagina(next(p for p in F.diseño("303", 2027)["paginas"] if p["hoja"] == "DP30303"), {30: "X"})


def test_con_el_iva_anual_de_2027_los_demas_modelos_se_hacen(b):
    """Con el IVA en declaración anual (2027) el fichero del 303 aún no se hace, pero el 130 del trimestre sí: antes no salía ninguno."""
    h = b.hoja(2027)
    h["datos"] |= {"regimen_iva": "anual"}
    h["ingresos"]["1"] = [{"fecha": "2027-03-31", "numero": "", "hasta": "", "nif": "", "nombre": "Caja", "base": "10000", "tipo": "10", "cuota": "",
                           "retencion": ""}]
    b.guardar_hoja(2027, h)
    assert preparar(b, 2027, 1)["datos"]["anual"]
    hechos, problemas = F.hacer(b, 2027, 1)
    assert list(hechos) == ["130"] and not any("303" in x for x in problemas)  # hasta enero no hay 303 que presentar
    assert F.leer(hechos["130"], "130", 2027)[1]["01"] == 10000
    hechos, problemas = F.hacer(b, 2027, 4)
    assert "303" not in hechos and any(x.startswith("303: el modelo de la declaración anual del IVA aún no está aprobado") for x in problemas)
    assert F.hacer_anual(b, 2027)[0] is None and "falta la Orden" in F.hacer_anual(b, 2027)[1][0]


def test_lo_que_el_131_obliga_a_contestar():
    """Los «datos de cumplimentación obligatoria» de la página de la actividad, como los admite el servicio de validación de la AEAT
    (ServaliDos, 22-dic-2026): los vehículos (y si el único pasa de 1.000 kg), el tramo de población y el indicador de las actividades
    que comparten epígrafe. De ellos saca el formulario los índices correctores, y rechaza el fichero si no le sale lo mismo."""
    from facturas import modulos

    o = modulos.orden(2026)["actividades"]
    bar, camion, taxi = (modulos.actividad(2026, e) for e in ("673.2", "722", "721.2"))
    calzado, otros = (a for e, a in sorted(o.items()) if e.startswith("691.9"))
    quiosco = next(a for e, a in o.items() if e.startswith("659.4") and "en quioscos" in a["actividad"] and "excepto" not in a["actividad"])
    libreria = next(a for e, a in o.items() if e.startswith("659.4") and "excepto en quioscos" in a["actividad"])
    v = F._vehiculos
    # sin el número escrito: «como mucho un vehículo, de hasta 1.000 kg» va como uno que no pasa de 1.000 kg
    assert v(bar, {"vehiculo": True, "un_local": True}) == {13: "1", 14: " ", 15: " ", 16: "2"}
    assert v(bar, {"vehiculos": 0, "vehiculo": True, "un_local": True}) == {13: "0", 14: " ", 15: " ", 16: "0"}
    assert v(bar, {"vehiculos": 1, "un_local": True})[16] == "1" and v(bar, {"vehiculos": 3, "un_local": True}) == {13: "3", 14: " ", 15: " ", 16: "0"}
    assert v(bar, {})[13] == "0"  # sin un solo local no hay índice que dependa de ello
    with pytest.raises(F.NoSeHace, match="cuántos vehículos"):  # un solo local y sin saber de vehículos: el índice no se puede cotejar
        v(bar, {"un_local": True})
    # transporte: al menos uno, y lo que diga el índice especial (uno solo, tractocamiones)
    assert v(camion, {"transporte": "un_vehiculo"}) == {13: "1", 14: " ", 15: " ", 16: "0"}
    assert v(camion, {"transporte": "un_tractocamion"}) == {13: "1", 14: " ", 15: "X", 16: "0"}
    assert v(camion, {"transporte": "tractocamiones", "vehiculos": 3}) == {13: "3", 14: "X", 15: " ", 16: "0"}
    for md, falta in (({}, "cuántos vehículos"), ({"vehiculos": 0}, "al menos un vehículo"), ({"transporte": "un_vehiculo", "vehiculos": 2}, "no dicen lo mismo"),
                      ({"vehiculos": 1}, "no dicen lo mismo")):
        with pytest.raises(F.NoSeHace, match=falta):
            v(camion, md)
    assert v(taxi, {"vehiculos": 1})[13] == "1"  # el taxi va por la población, no por los vehículos
    # el municipio: siempre, salvo en el transporte; quioscos y taxis, con sus tramos
    m = F._municipio
    assert [m(bar, p) for p in (1500, 2000, 3000, 5000, 30000)] == ["1", "1", "2", "2", "3"] and m(camion, None) == "0"
    with pytest.raises(F.NoSeHace, match="población"):
        m(bar, None)
    assert [m(taxi, p) for p in (1500, 8000, 30000, 80000, 500000)] == ["5", "4", "3", "2", "1"]
    assert m(quiosco, 500000, True) == "1" and [m(quiosco, p) for p in (500000, 30000, 3000, 900)] == ["2", "3", "4", "5"]
    assert m(libreria, 30000) == "3"
    # el indicador de las dos actividades del mismo epígrafe
    assert [F._auxiliar(a, "131") for a in (calzado, otros, libreria, quiosco, camion, bar)] == ["1", "2", "1", "2", " ", " "]
    assert [F._auxiliar(a, "303") for a in (calzado, otros, camion, bar)] == ["1", "2", "1", " "]


def _de_temporada(tmp_path):
    """El bar del perfil `modulos_bar` como actividad de temporada: abre 120 días (110 el año anterior), ninguno en el 1.º trimestre.
    Las unidades de la primera columna son las del año anterior, por sus días: las 6 mesas, 1,80."""
    d = tmp_path / "temporada"
    _modulo("modulos_bar").crear(d)
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    h = b.hoja(2026)
    h["modulos"] |= {"alta": "", "temporada": "120", "dias_antes": "110", "dias1": "0", "dias2": "30", "dias3": "70", "dias4": "20",
                     "mesas_capacidad": "6x4", "enero": h["modulos"]["enero"] | {"mesas": "1,80"},
                     "media": {"personal no asalariado": "1", "personal asalariado": "1", "potencia electrica": "10", "longitud barra": "8"}}
    b.guardar_hoja(2026, h)
    return b


def test_actividad_de_temporada(tmp_path):
    """Los ficheros de una actividad de temporada, como los admite el servicio de validación de la AEAT (ServaliDos, 22-dic-2026): los
    días de ejercicio del trimestre y los del año anterior, las mesas por días (cortando en el segundo decimal), la cuota mínima con
    el índice de temporada y, en el trimestre que no abre, un 131 negativo sin la página de la actividad."""
    b = _de_temporada(tmp_path)
    hechos, _ = F.hacer(b, 2026, 2)  # el 2.º trimestre abre 30 días
    campos, casillas = F.leer(hechos["131"], "131", 2026)
    dpa = {n: v for (p, n), v in campos.items() if p == "DPA"}
    assert (dpa[9], dpa[65], dpa[60], dpa[34], dpa[35], dpa[48]) == ("110", "30", "0135", "04", "0006", "0000000180")
    assert casillas["09"] == 100 and casillas["11"] == 0  # la rebaja del 1.º trimestre, que no abrió, no se arrastra
    campos, casillas = F.leer(hechos["303"], "303", 2026)
    rs = {n: v for (p, n), v in campos.items() if p == "DP30302"}
    assert (rs[90], rs[91], rs[40], rs[105], rs[106], rs[107], rs[28]) == ("110", "30", "135", "04", "0006", "000", "0000000180")
    assert casillas["47"] == round(int(rs[38]) / 100 / 110 * 30 * 2 / 100 * 1.35, 2)  # el 2 % de la cuota de 30 días, por el índice

    hechos, _ = F.hacer(b, 2026, 1)  # el 1.º no abre: se declara igual, con cero
    assert "<T131DPA" not in hechos["131"]
    campos, casillas = F.leer(hechos["131"], "131", 2026)
    assert campos["Pág. 1", 6] == "N" and not campos["Pág. 1", 13].strip() and campos["Pág. 1", 56] == "0"
    assert not any(casillas.get(k) for k in ("01", "02", "07", "09", "13", "15"))
    campos, casillas = F.leer(hechos["303"], "303", 2026)
    rs = {n: v for (p, n), v in campos.items() if p == "DP30302"}
    assert (rs[22], rs[90], rs[91], rs[28]) == ("6732", "110", "00", "0000000180") and not casillas.get("47") and campos["DP30301", 6] == "N"

    hechos, _ = F.hacer(b, 2026, 4)  # el 4.º abre 20 días, paga menos que la rebaja de 100 € y liquida el IVA del año
    campos, casillas = F.leer(hechos["131"], "131", 2026)
    assert casillas["15"] < 0 and campos["Pág. 1", 6] == "N" and campos["DPA", 65] == "20"  # el negativo del 4T, como negativa
    campos, casillas = F.leer(hechos["303"], "303", 2026)
    rs = {n: v for (p, n), v in campos.items() if p == "DP30302"}
    assert (rs[93], rs[107], rs[28], rs[44]) == ("120", "120", "0000000197", "135")  # 6 mesas 120 días de 365: 1,97
    c, g, minima = int(rs[38]) / 100, int(rs[43]) / 100, int(rs[48]) / 100
    assert minima == round(c * 6 / 100 * 1.35, 2) and casillas["48"] == max(round((c - g) * 1.35, 2), minima)

    # sin las mesas por capacidad no se puede saber cuántas hay (las de la primera columna ya van por días): no se hacen
    h = b.hoja(2026)
    h["modulos"]["mesas_capacidad"] = ""
    b.guardar_hoja(2026, h)
    hechos, problemas = F.hacer(b, 2026, 2)
    assert "131" not in hechos and "303" not in hechos and sum("Mesas por capacidad" in x for x in problemas) == 2


def test_sin_actividad_en_el_trimestre_no_se_hace(tmp_path):
    """Antes del alta o después del cese no hay nada que declarar: ni 131 (el formulario no lo admite con cero días) ni 303, salvo el
    del 4.º trimestre, que lleva la liquidación del IVA del año también después del cese."""
    d = tmp_path / "transporte"
    _modulo("modulos_transporte").crear(d)  # cesa el 30 de septiembre
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Camión, Transportes", "telefono": "", "contacto": ""})
    hechos, problemas = F.hacer(b, 2026, 3)
    assert "131" in hechos and "303" in hechos
    hechos, problemas = F.hacer(b, 2026, 4)
    assert "131" not in hechos and any(x.startswith("131: sin actividad en el trimestre") for x in problemas)
    _, casillas = F.leer(hechos["303"], "303", 2026)
    assert casillas["50"] == 3960.8  # la liquidación del año
    d = tmp_path / "bar"
    _modulo("modulos_bar").crear(d)  # alta el 1 de abril
    b = Bandeja(d)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Nuevo, Bar", "telefono": "", "contacto": ""})
    hechos, problemas = F.hacer(b, 2026, 1)
    assert "131" not in hechos and "303" not in hechos
    assert sum("sin actividad en el trimestre" in x for x in problemas) == 2 and any("4.º trimestre" in x for x in problemas)


def test_el_negativo_del_cuarto_trimestre_va_como_negativa():
    """Un 130 que sale negativo por la rebaja del art. 110.3.c: «a deducir» (B) en los tres primeros trimestres; en el 4.º, que ya no
    tiene pagos detrás, Hacienda solo lo admite como negativa (N; error 3921 de su servicio de validación, 22-dic-2026)."""
    d = F.diseño("130", 2026)
    for t, letra in ((2, "B"), (4, "N")):
        paginas = F.m130(d, 2026, t, "00000001R", "INVENTADO GOMEZ", "LUIS", {"12": 0, "13": 100, "14": -100, "17": -100, "19": -100}, {})
        campos, casillas = F.leer(F._cabecera(d, 2026, f"{t}T", paginas, "0.2", ""), "130", 2026)
        assert campos["DR 13001", 6] == letra and casillas["19"] == -100


def test_la_devolucion_del_ultimo_303_es_de_todo_el_saldo(tmp_path):
    """Al acabar el año se puede pedir la devolución de lo que queda a favor (art. 115.Uno de la Ley del IVA), y es de todo el saldo: lo
    que venía de trimestres anteriores se aplica entero (78 = 110, 87 = 0). El formulario de la AEAT no admite una devolución que deje
    algo a compensar (error 5133 de su servicio de validación), así que antes no se podía pedir con saldo de otros trimestres. Se pide
    escribiendo la cuenta en «Datos del año»; sin ella, todo queda a compensar."""
    from facturas import cuentas, partidas

    m = tmp_path / "normal"
    _modulo("normal").crear(m)
    b = Bandeja(m)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Inventado, Normal", "telefono": "600000000", "contacto": "Normal"})
    iva = preparar(b, 2026, 4)["modelos"][3][0]
    assert (iva["46"], iva["110"], iva["78"], iva["87"], iva["71"]) == (3150, 11802, 3150, 8652, 0) and "73" not in iva
    hechos, _ = F.hacer(b, 2026, 4)
    assert F.leer(hechos["303"], "303", 2026)[0]["DP30301", 6] == "N"

    def pantalla(t):  # lo que la pantalla del trimestre sabe del 303: si cierra el año, si se pide la devolución y el saldo que queda
        m = cuentas.ver(b, 2026, t)["modelos"][0]
        return m["nombre"], m["cierra"], m["devuelve"], m["saldo"]

    # aunque el 4T salga a cero, quedan 8.652 € a favor: la pantalla lo dice (y cómo pedir que se devuelvan); en el 3T no toca
    assert pantalla(4) == ("303", True, False, 8652) and pantalla(3) == ("303", False, False, 0)

    def escribir(datos, año=2026):
        hoja = b.hoja(año)
        b.guardar_hoja(año, hoja | {"datos": hoja["datos"] | datos, "version": hoja["version"] + 1})

    # una cuenta que no es un IBAN se dice y no pide nada
    escribir({"devolucion": "ES00 0000"})
    p = preparar(b, 2026, 4)
    assert [e["campo"] for e in p["errores"] if e["lista"] == "datos"] == ["devolucion"] and not p["devolver"]
    escribir({"devolucion": "es91 2100 0418 4502 0005 1332"})  # como la escribe una persona
    p = preparar(b, 2026, 4)
    iva = p["modelos"][3][0]
    assert p["datos"]["devolucion"] == IBAN and p["devolver"] and (iva["46"], iva["110"], iva["78"], iva["87"], iva["71"], iva["73"]) == (3150, 11802, 11802, 0, -8652, 8652)
    assert all("73" not in x and x["78"] <= max(0, x["46"]) for x, _ in p["modelos"][:3])  # solo en el último del año
    assert pantalla(4) == ("303", True, True, 0)
    assert preparar(b, 2026, 3)["modelos"][2][0]["87"] > 0
    # el fichero: «D» con la cuenta de los datos del año, sin pedirla al hacerlo; el 3T sigue igual
    hechos, problemas = F.hacer(b, 2026, 4)
    campos, casillas = F.leer(hechos["303"], "303", 2026)
    assert (campos["DP30301", 6], campos["DP303DID", 6].rstrip(), campos["DP303DID", 11]) == ("D", IBAN, "1")
    assert (casillas["110"], casillas["78"], casillas.get("87", 0), casillas["71"]) == (11802, 11802, 0, -8652)
    assert not any("devoluci" in x for x in problemas)
    assert F.leer(F.hacer(b, 2026, 3)[0]["303"], "303", 2026)[0]["DP30301", 6] in "CN"
    # el 390: todo en la 98, nada en la 97 ni en la 662
    a = cuentas.anual(b, 2026)
    assert (a["390"]["97"], a["390"]["98"], a["390"]["662"]) == (0, 8652, 0)
    assert a["390"]["86"] == round(a["390"]["95"] - a["390"]["98"], 2)
    # en la contabilidad, lo que se pide pasa de la 4700 a la 4709 (ya no se compensa: se cobra)
    cierre = next(x for x in partidas.llevar(b, 2026)["asientos"] if x["concepto"] == "Liquidación del IVA del 4T")
    hacienda = {x["cuenta"]: round(x["debe"] - x["haber"], 2) for x in cierre["apuntes"] if x["cuenta"].startswith("47") and x["cuenta"] not in ("477", "472")}
    assert hacienda == {"4700": -11802, "4709": 8652}
    # presentado así, el año siguiente no espera nada a compensar; si se escribe lo que había, se avisa
    cuentas.presentar(b, 2026, 4)
    assert b.cierres[2026][4]["303"]["73"] == 8652
    assert not any("a compensar que venía del año anterior" in x for _, x in preparar(b, 2027, 1)["avisos"])
    escribir({"pendiente": "8652"}, 2027)
    aviso = [x for _, x in preparar(b, 2027, 1)["avisos"] if "a compensar que venía del año anterior" in x]
    assert len(aviso) == 1 and "pidiendo la devolución de 8.652,00 €" in aviso[0] and "si pediste" not in aviso[0]


def test_la_devolucion_que_deja_algo_a_compensar_no_se_hace():
    """Un 303 «a devolver» con casilla 87 no lo admite el formulario: mejor decirlo que hacer un fichero que la sede rechaza."""
    from facturas.trimestre import modelo_303

    iva = modelo_303(4, [], [], pendiente=500)
    iva.update({"46": -100, "27": 0, "45": 100, "71": -100, "87": 500, "78": 0})  # como lo calculaba antes: devolver lo del trimestre
    d = F.diseño("303", 2026)
    with pytest.raises(F.NoSeHace, match="todo el saldo"):
        F.m303(d, 2026, 4, "12345678Z", "INVENTADO UNO", iva, {"devolver": True, "iban": IBAN})
    assert modelo_303(4, [], [], pendiente=500, devolver=True)["71"] == -500  # y el cálculo ya no lo deja así


def test_lo_presentado_manda_sobre_la_cuenta_de_la_devolucion(tmp_path):
    """Con el último 303 ya marcado como presentado, escribir (o quitar) después la cuenta de la devolución no cambia lo declarado: las
    cuentas, el 390 y el año siguiente siguen lo que se presentó, y se avisa de que una cosa y otra no dicen lo mismo."""
    from facturas import cuentas

    m = tmp_path / "normal"
    _modulo("normal").crear(m)
    b = Bandeja(m)
    guardar_terceros(b, b.terceros["version"], {}, {"nombre": "Inventado Inventado, Normal", "telefono": "600000000", "contacto": "Normal"})

    def escribir(cuenta):
        hoja = b.hoja(2026)
        b.guardar_hoja(2026, hoja | {"datos": hoja["datos"] | {"devolucion": cuenta}, "version": hoja["version"] + 1})

    def aviso(t=4):
        return [x for _, x in preparar(b, 2026, t)["avisos"] if "se marcó como presentado" in x]

    cuentas.presentar(b, 2026, 4)  # sin pedirla: 8.652 € a compensar
    assert not aviso()
    escribir(IBAN)
    p = preparar(b, 2026, 4)
    assert not p["devolver"] and p["modelos"][3][0]["87"] == 8652 and "73" not in p["modelos"][3][0]
    assert len(aviso()) == 1 and "sin pedir la devolución" in aviso()[0] and not aviso(3)
    a = cuentas.anual(b, 2026)["390"]
    assert (a["97"], a["98"], a["662"]) == (0, 0, 8652)
    assert F.leer(F.hacer(b, 2026, 4)[0]["303"], "303", 2026)[0]["DP30301", 6] == "N"
    # al revés: presentado pidiéndola, y luego se quita la cuenta
    cuentas.deshacer_presentado(b, 2026, 4)
    cuentas.presentar(b, 2026, 4)
    assert b.cierres[2026][4]["303"]["73"] == 8652 and not aviso()
    escribir("")
    p = preparar(b, 2026, 4)
    assert p["devolver"] and p["modelos"][3][0]["73"] == 8652 and len(aviso()) == 1 and "ya no está la cuenta" in aviso()[0]
    assert cuentas.anual(b, 2026)["390"]["98"] == 8652
    hechos, problemas = F.hacer(b, 2026, 4)  # sin cuenta no hay fichero de un 303 que pide la devolución, y se dice
    assert "303" not in hechos and any("falta la cuenta" in x for x in problemas)
