"""Ventanilla única de la Unión (OSS): emitir con el IVA del país del comprador, su registro VERI*FACTU (clave 17, N2), el 303 (123), el
390 (126), la contabilidad y el 369 del trimestre con su fichero."""

import subprocess
from datetime import date
from pathlib import Path

import pytest

from facturas import oss
from facturas import verifactu as vf
from facturas.bandeja import Bandeja
from facturas.cuentas import anual, ficheros, guardar_terceros, preparar
from facturas.ejemplo import crear as ejemplo
from facturas.emitir import Emision, NoSePuede

ESQUEMAS = Path(__file__).resolve().parent.parent / "docs" / "verifactu"
MARIE = {
    "nombre": "Marie Inventée",
    "nif": "FR-ID-12345678",
    "pais": "FR",
    "direccion": "1 rue Fausse, 75001 Paris",
}


@pytest.fixture
def e(tmp_path):
    ejemplo(tmp_path)
    x = Emision(Bandeja(tmp_path))
    x.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    return x


def test_tipos_de_cada_pais():
    assert (
        oss.clase_tipo("FR", 20) == "S"
        and oss.clase_tipo("FR", 5.5) == "R"
        and oss.clase_tipo("FR", 21) is None
    )
    assert (
        oss.clase_tipo("FI", 25.5) == "S"
        and "ES" not in oss.tabla()
        and len(oss.tabla()) == 26
    )


def test_emitir_por_la_ventanilla_unica(e, tmp_path):
    f = e.emitir(
        {
            "tipo": "F2",
            "oss": {"clase": "bienes", "pais": "FR"},
            "lineas": [
                {"concepto": "Aceite", "precio": 100, "tipo": 20},
                {"concepto": "Libro", "precio": 10, "tipo": 5.5},
            ],
        },
        date(2026, 5, 4),
    )
    assert (f["total"], f["cuota"], f["iva_oss"], f["a_pagar"]) == (
        110,
        0,
        20.55,
        130.55,
    )
    xml = e.pendientes()[-1]["xml"]
    assert (
        xml.count("<sf:ClaveRegimen>17</sf:ClaveRegimen>") == 2
        and xml.count("<sf:CalificacionOperacion>N2</sf:CalificacionOperacion>") == 2
    )
    assert (
        "TipoImpositivo" not in xml
        and "<sf:CuotaTotal>0.00</sf:CuotaTotal><sf:ImporteTotal>110.00</sf:ImporteTotal>"
        in xml
    )
    g = e.emitir(
        {
            "tipo": "F1",
            "cliente": MARIE,
            "oss": {"clase": "servicios"},
            "lineas": [{"concepto": "Curso en línea", "precio": 50, "tipo": 20}],
        },
        date(2026, 5, 5),
    )
    assert g["oss"] == {"clase": "servicios", "pais": "FR"}
    assert (
        "<sf:IDOtro><sf:CodigoPais>FR</sf:CodigoPais><sf:IDType>04</sf:IDType>"
        in e.pendientes()[-1]["xml"]
    )  # un particular: su documento
    import xml.etree.ElementTree as ET

    lote = tmp_path / "lote.xml"
    lote.write_text(
        ET.tostring(
            vf.lote(e.emisor(), [x["xml"] for x in e.pendientes()]), encoding="unicode"
        )
    )
    r = subprocess.run(
        [
            "xmllint",
            "--nonet",
            "--noout",
            "--schema",
            str(ESQUEMAS / "SuministroLR.xsd"),
            str(lote),
        ],
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr
    (tmp_path / "f.pdf").write_bytes(e.pdf(f["numserie"]))
    texto = subprocess.run(
        ["pdftotext", "-layout", str(tmp_path / "f.pdf"), "-"],
        capture_output=True,
        text=True,
    ).stdout
    assert (
        "IVA (FR): 20,00" in texto
        and "TOTAL 130,55" in texto
        and "Ventanilla única" in texto
    )


def test_lo_que_no_vale(e):
    with pytest.raises(NoSePuede, match="uno de los de FR"):
        e.emitir(
            {
                "tipo": "F2",
                "oss": {"clase": "bienes", "pais": "FR"},
                "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 21}],
            },
            date(2026, 5, 4),
        )
    with pytest.raises(NoSePuede, match="otro país de la UE"):
        e.emitir(
            {
                "tipo": "F2",
                "oss": {"clase": "bienes", "pais": "ES"},
                "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 21}],
            },
            date(2026, 5, 4),
        )
    with pytest.raises(NoSePuede, match="es una empresa"):
        e.emitir(
            {
                "tipo": "F1",
                "cliente": MARIE | {"nif": "FR11123456782"},
                "oss": {"clase": "bienes"},
                "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 20}],
            },
            date(2026, 5, 4),
        )
    with pytest.raises(NoSePuede, match="bienes"):
        e.emitir(
            {
                "tipo": "F2",
                "oss": {"pais": "FR"},
                "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 20}],
            },
            date(2026, 5, 4),
        )


def test_el_trimestre_el_369_y_el_año(e, tmp_path):
    b = e.b
    e.emitir(
        {
            "tipo": "F2",
            "oss": {"clase": "bienes", "pais": "FR"},
            "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 20}, {"concepto": "Cosa", "precio": 10, "tipo": 5.5}],
        },
        date(2026, 5, 4),
    )
    e.emitir(
        {
            "tipo": "F2",
            "oss": {"clase": "servicios", "pais": "DE"},
            "lineas": [{"concepto": "Cosa", "precio": 200, "tipo": 19}],
        },
        date(2026, 6, 1),
    )
    p = preparar(b, 2026, 2)
    assert (
        p["modelos"][1][0]["123"] == 310 and "123" not in p["modelos"][0][0]
    )  # ventas sin IVA español, en la informativa 123
    assert p["m369"]["total"] == round(20 + 0.55 + 38, 2) and sorted(
        p["m369"].filas
    ) == [("bienes", "FR", 5.5), ("bienes", "FR", 20), ("servicios", "DE", 19)]
    assert [g for g, x in p["avisos"] if x.startswith("Modelo 369 (") and "31/07/2026" in x] == ["ojo"]  # que lo haya no impide presentar nada
    assert any(
        "opción por el IVA del país de destino" in x for _, x in p["avisos"]
    )  # menos de 10.000 €
    guardar_terceros(
        b,
        b.terceros["version"],
        {},
        {
            "nombre": "Bar de Ejemplo",
            "telefono": "600000000",
            "contacto": "Persona Inventada",
        },
    )
    _, hechos = ficheros(b, 2026, 2)
    f = next(x for x in hechos if x.suffix == ".369")
    texto = f.read_bytes().decode("latin-1")
    assert (
        f.name == "2026_2T.369"
        and texto.startswith("<T369020262T0000>")
        and texto.endswith("</T369020262T0000>")
    )
    p04 = texto[328 + 110 : 328 + 110 + 1423]
    assert (
        p04.startswith("<T36904>MOSS D")
        and p04[202:204] == " 2"
        and not p04[204:220].strip()  # las fechas, solo si no es el trimestre entero
        and p04[221:223] == "DE"
        and p04[223:228] == "01900"
    )
    assert (
        p04[228] == "S"
        and p04[229:246] == "00000000000020000"
        and p04[246:263] == "00000000000003800"
        and p04.endswith("</T36904>")
    )
    p05 = texto[328 + 110 + 1423 : 328 + 110 + 1423 + 1211]
    assert (
        p05.startswith("<T36905>")
        and p05[9:11] == "FR"
        and p05[16] == "R"
        and p05[58] == "S"
    )  # primero el 5,5 % (R), luego el 20 % (S)
    a = anual(b, 2026)["390"]
    assert a["126"] == 310
    from facturas import partidas

    r = partidas.llevar(b, 2026)
    assert all(c["cuadra"] for c in r["comprobaciones"]), [
        c for c in r["comprobaciones"] if not c["cuadra"]
    ]


def test_limite_de_10000(e):
    """Con más de 10.000 € de ventas a particulares de la UE ya no es una opción: el aviso de la opción desaparece."""
    e.emitir({"tipo": "F1", "cliente": MARIE, "oss": {"clase": "bienes"}, "lineas": [{"concepto": "Cosa", "precio": 11000, "tipo": 20}]}, date(2026, 5, 4))
    textos = " | ".join(x for _, x in preparar(e.b, 2026, 2)["avisos"])
    assert "Modelo 369" in textos and "opción por el IVA del país de destino" not in textos


DECLARANTE = {"nombre": "Bar de Ejemplo", "telefono": "600000000", "contacto": "Persona Inventada"}


def _vende(e, dia, precio, cliente=MARIE, tipo=20):
    return e.emitir({"tipo": "F1", "cliente": cliente, "oss": {"clase": "bienes"}, "lineas": [{"concepto": "Aceite", "precio": precio, "tipo": tipo}]}, dia)


def _p08(hechos, nombre):
    """Las correcciones del fichero: [(país, ejercicio, tipo de periodo, periodo, cuota)]."""
    s = next(f for f in hechos if f.name == nombre).read_bytes().decode("latin-1")
    p = s[s.index("<T36908>") + 9:]
    return [tuple(x) for i in range(28) if (x := [p[26 * i:26 * i + 2], p[26 * i + 2:26 * i + 6], p[26 * i + 6], p[26 * i + 7:26 * i + 9], int(p[26 * i + 9:26 * i + 26] or 0) / 100]
                                                 if p[26 * i:26 * i + 2].strip() else None)]


def test_corregir_lo_de_un_trimestre_ya_declarado(e):
    """La devolución de una venta de un trimestre ya declarado se restaba de las ventas del trimestre y luego dejaba el 369 sin fichero. Va en
    las correcciones de aquel trimestre (apartado 7), con la diferencia de IVA. Lo que un país tiene que devolver no se resta de lo de otro."""
    b = e.b
    guardar_terceros(b, b.terceros["version"], {}, DECLARANTE)
    hans = MARIE | {"nombre": "Hans Erfunden", "nif": "DE-ID-1", "pais": "DE", "direccion": "Falsche Straße 1, Berlin"}
    f, g = _vende(e, date(2026, 2, 10), 1000), _vende(e, date(2026, 2, 11), 100, hans, 19)
    assert _p08(ficheros(b, 2026, 1)[1], "2026_1T.369") == []
    r = e.rectificar(f["numserie"], [{"concepto": "Devolución", "precio": -200, "tipo": 20}], hoy=date(2026, 5, 4))
    e.rectificar(g["numserie"], [{"concepto": "Devolución", "precio": -100, "tipo": 19}], hoy=date(2026, 5, 5))
    _vende(e, date(2026, 5, 20), 500)
    p, hechos = ficheros(b, 2026, 2)
    # Francia, 100 € de lo de ahora menos 40 de lo devuelto; Alemania, 19 a favor: no se restan de Francia
    assert _p08(hechos, "2026_2T.369") == [("DE", "2026", "T", " 1", -19), ("FR", "2026", "T", " 1", -40)]
    assert p["m369"].resultado["saldos"] == {"DE": -19, "FR": 60} and p["m369"]["total"] == 60
    textos = [x for _, x in p["avisos"] if "369" in x]
    assert any("Alemania, 1.er trimestre de 2026, -19,00 €; Francia, 1.er trimestre de 2026, -40,00 €" in x for x in textos)
    assert any("IVA a tu favor en Alemania, 19,00 €" in x for x in textos) and not any(x.startswith("369: ") for x in textos)
    from facturas.cuentas import ver

    m = next(x for x in ver(b, 2026, 2)["modelos"] if x["nombre"] == "369")
    assert [(c["texto"], c["importe"]) for c in m["casillas"]] == [
        ("Ventas a distancia de bienes a Francia, IVA del 20 %", 100), ("Corrección de lo declarado de Alemania en el 1.er trimestre de 2026", -19),
        ("Corrección de lo declarado de Francia en el 1.er trimestre de 2026", -40), ("Total del IVA de otros países a ingresar", 60)]
    # rectificar la rectificativa es corregir otra vez el 1T; y lo de su mismo trimestre se resta sin más
    e.rectificar(r["numserie"], [{"concepto": "No se devolvió tanto", "precio": 50, "tipo": 20}], hoy=date(2026, 7, 6))
    h = _vende(e, date(2026, 7, 6), 800)
    e.rectificar(h["numserie"], [{"concepto": "Devolución", "precio": -100, "tipo": 20}], hoy=date(2026, 8, 20))
    p, hechos = ficheros(b, 2026, 3)
    assert _p08(hechos, "2026_3T.369") == [("FR", "2026", "T", " 1", 10)] and p["m369"]["total"] == 150 and list(p["m369"].filas.values())[0]["cuota"] == 140


def test_correcciones_con_mas_de_tres_años_o_sin_saber_de_que_venta():
    def lineas(**k):
        return [{"t": 2, "fecha": "2026-05-04", "numero": "R-1", "base": -200, "cuota": 0, "oss": "FR", "oss_clase": "bienes", "tipo_oss": 20, "iva_oss": -40, **k}]

    def avisos(**k):
        return [x for _, x in oss.avisos(2, lineas(**k)) if x.startswith("369: ")]

    assert oss.corrige(lineas(rectifica="2026-04-30")[0]) is None and oss.corrige(lineas(rectifica="2025-05-10")[0]) == (2025, 2)
    assert avisos(rectifica="2026-04-30") == [] == avisos(rectifica="2023-04-01")  # el del 2T de 2023 se presentó hasta el 31-jul-2023: justo
    assert "más de tres años" in avisos(rectifica="2023-03-31")[0] and "Francia, 1.er trimestre de 2023" in avisos(rectifica="2023-03-31")[0]
    assert "no dicen qué venta rectifican (R-1)" in avisos()[0]


def test_el_369_sin_ventas_y_su_plazo(e):
    """Dado de alta en la ventanilla, el 369 se presenta también el trimestre sin ventas («sin actividad»): no se decía."""
    b = e.b
    guardar_terceros(b, b.terceros["version"], {}, DECLARANTE)
    assert not preparar(b, 2026, 1)["m369"].toca
    _vende(e, date(2026, 5, 20), 500)
    assert not preparar(b, 2026, 1)["m369"].toca  # antes de empezar, no
    for año, t, hasta in ((2026, 3, "31/10/2026"), (2026, 4, "31/01/2027"), (2027, 1, "30/04/2027")):
        p, hechos = ficheros(b, año, t)
        s = next(f for f in hechos if f.name == f"{año}_{t}T.369").read_bytes().decode("latin-1")
        assert s[328 + 110 + 220] == "1" and any(f"se presenta igual, sin actividad, hasta el {hasta}" in x for _, x in p["avisos"])
    assert f"{oss.plazo(2026, 4):%A}" in ("Sunday", "domingo")  # no se alarga: el 31 de enero de 2027 es domingo
    p, _ = ficheros(b, 2026, 2)
    assert any("hasta el 31/07/2026, aunque caiga en fin de semana" in x for _, x in p["avisos"])


def test_el_369_en_el_inicio_la_tesoreria_y_la_contabilidad(e):
    """El 369 no salía en los plazos de «Inicio» ni en la previsión, y su cargo del banco se quedaba «sin explicar» en la contabilidad."""
    from facturas import partidas, pasos
    from facturas.banco import Banco
    from facturas.cuentas import presentar, presentar_aparte
    from facturas.resumen import ver
    from facturas.tesoreria import impuestos

    b = e.b
    _vende(e, date(2026, 5, 20), 500), _vende(e, date(2026, 11, 20), 300)
    dichos = [x for x in ver(b, hoy=date(2026, 7, 1))["plazos"] if x["modelos"] == ["369"]]
    assert [(x["fecha"], x["importes"], x["enlace"]) for x in dichos] == [("2026-07-31", [("369", 100)], "/trimestre#2026/2")]
    assert [x["fecha"] for x in ver(b, hoy=date(2027, 1, 2))["plazos"] if "369" in x["modelos"]] == ["2027-01-31"]  # domingo: no se alarga
    assert not [x for x in ver(b, hoy=date(2026, 4, 1))["plazos"] if "369" in x["modelos"]]
    # vence después que el trimestre: que este esté presentado no dice nada de él, y se marca aparte
    presentar(b, 2026, 2)
    (x,) = [x for x in ver(b, hoy=date(2026, 7, 22))["plazos"] if "369" in x["modelos"]]
    assert (x["presentado"], x["aparte"]) == (False, {"369": "369 2T"})
    (v,) = ver(b, hoy=date(2026, 8, 3))["vencidos"]
    assert v["texto"].startswith("El 369 del 2T de 2026 venció el 31/07/2026 y no consta como presentado") and v["aparte"] == ["369 2T"]
    (paso,) = [x for x in pasos.ver(b, hoy=date(2026, 8, 3))["pasos"] if x["tipo"] == "vencido"]
    assert paso["titulo"] == "Presenta lo de abril a junio de 2026: IVA de otros países de la UE (369)" and paso["marcar"] == {"año": 2026, "claves": ["369 2T"]}
    presentar_aparte(b, 2026, ["369 2T"])
    assert ver(b, hoy=date(2026, 8, 3))["vencidos"] == [] and all(x["presentado"] for x in ver(b, hoy=date(2026, 7, 22))["plazos"] if "369" in x["modelos"])
    sale, _ = impuestos(b, date(2026, 7, 21), date(2026, 8, 31))  # el del 2T ya ha pasado para los demás; el 369, no
    assert [(x["fecha"], x["texto"], x["importe"]) for x in sale] == [("2026-07-31", "Modelo 369 del 2T de 2026", 100)]
    Banco(b).meter("e.csv", "Fecha;Concepto;Importe\n30/07/2026;AEAT MODELO 369;-100,00\n".encode())
    r = partidas.llevar(b, 2026)
    pago = next(a for a in r["asientos"] if "AEAT MODELO 369" in a["concepto"])
    assert [(x["cuenta"], x["debe"], x["haber"]) for x in pago["apuntes"]] == [("4759", 100, 0), ("572", 0, 100)]
    assert pago["concepto"].startswith("Pago: IVA de otros países de la UE (369) del 2T")


# Las páginas con algo dentro del fichero de ejemplo de la AEAT («DR_UN_12345678A_2021_3_EPbienes-servicios-correcciones.txt», en la ayuda técnica
# del 369), sin los blancos del final; la 06 y la 07 (establecimientos en otros países) no se hacen
EJEMPLO_AEAT = {
    "04": "<T36904>MOSS DO                                      0 ES12345678A      EJEMPLO PRESENTACION FICHERO UN" + " " * 94
          + "2021T 3                0DE 1100S            22200             2442AT 3300S           222200            73326",
    "05": "<T36905> HR 2500S            44400            11100FI  500S            66600             3330",
    "08": "<T36908> AT2021T 1            20000",
}


def test_el_fichero_es_como_el_de_ejemplo_de_la_aeat():
    def f(base, cuota):
        return {"base": base, "cuota": cuota, "lineas": []}

    m = {"filas": {("servicios", "DE", 11): f(222, 24.42), ("servicios", "AT", 33): f(2222, 733.26), ("bienes", "HR", 25): f(444, 111), ("bienes", "FI", 5): f(666, 33.3)},
         "correcciones": {("AT", 2021, 1): f(0, 200)}, "saldos": {}, "total": 0}
    s = oss.fichero_369(2021, 3, {"nif": "12345678A", "nombre": "Ejemplo Presentación Fichero UN"}, m).decode("latin-1")
    assert len(s) == 13030 and s.startswith("<T369020213T0000>" + " " * 92 + "12345678A" + " " * 210 + "<T36900>") and s.endswith("</T36909></T369020213T0000>")
    import re

    from facturas.ficheros_aeat import diseño

    for p in diseño("369", 2021)["paginas"]:
        if (n := p["hoja"][4:6]) not in EJEMPLO_AEAT:
            continue
        mio, suyo, i = s[s.index(f"<T369{n}>"):], EJEMPLO_AEAT[n], 0
        for c in p["campos"]:
            a, b = mio[i:i + int(c["lon"])], suyo[i:i + int(c["lon"])].ljust(int(c["lon"]))
            i += int(c["lon"])
            if i <= len(suyo) + int(c["lon"]) and c["desc"] not in ("Tipo de pago", "Importe pagado"):  # cómo se paga se elige en la sede
                igual = re.sub(r"^[ 0]+(?=\d)", "", a) == re.sub(r"^[ 0]+(?=\d)", "", b) if c["tipo"].strip() == "Num" else a == b
                assert igual or not b.strip() and i > len(suyo), (n, c["n"], a, b)


def test_mas_de_28_filas():
    """A los 26 países con su tipo general y uno reducido no caben en una página: van en otra igual, con la «C» de complementaria. Daba error."""
    filas = {("bienes", p, t): {"base": 100, "cuota": t, "lineas": []} for p in oss.tabla() for t, _ in oss.tipos(p)[:2]}
    s = oss.fichero_369(2026, 1, {"nif": "00000001R", "nombre": "Ejemplo"}, {"filas": filas, "correcciones": {}, "saldos": {}, "total": 1}).decode("latin-1")
    una, otra = s.index("<T36905> "), s.index("<T36905>C")
    assert len(filas) > 28 and una < otra < s.index("<T36906>") and s.count("<T36904>") == 1
    paises = [s[i + 9 + 42 * j:i + 11 + 42 * j].strip() for i in (una, otra) for j in range(28)]
    assert len([p for p in paises if p]) == len(filas) and set(paises) - {""} == set(oss.tabla())


NIKOS = {"nombre": "Nikos Inventado", "nif": "AK 123456", "pais": "GR", "direccion": "Odos Pseftiki 1, 10431 Atenas"}


def test_a_un_cliente_de_grecia(e, tmp_path):
    """Grecia es GR como país del cliente (ISO, el que va al registro) y EL en la tabla de la ventanilla única, como en su número de IVA:
    la factura completa a un cliente de Grecia no se podía emitir ni con GR («otro país de la UE») ni con EL («su código de dos letras»)."""
    for cliente, o in ((NIKOS, {"clase": "bienes"}), (NIKOS, {"clase": "bienes", "pais": "EL"}), (NIKOS | {"pais": "EL"}, {"clase": "bienes", "pais": "GR"})):
        f = e.emitir({"tipo": "F1", "cliente": cliente, "oss": o, "lineas": [{"concepto": "Aceite", "precio": 100, "tipo": 24}]}, date(2026, 5, 4))
        assert f["oss"] == {"clase": "bienes", "pais": "EL"} and f["destinatario"]["pais"] == "GR" and (f["total"], f["iva_oss"], f["a_pagar"]) == (100, 24, 124)
        xml = e.pendientes()[-1]["xml"]  # en el registro, el código ISO
        assert "<sf:IDOtro><sf:CodigoPais>GR</sf:CodigoPais><sf:IDType>04</sf:IDType>" in xml and "<sf:ClaveRegimen>17</sf:ClaveRegimen>" in xml and ">EL<" not in xml
    g = e.emitir({"tipo": "F2", "oss": {"clase": "servicios", "pais": "GR"}, "lineas": [{"concepto": "Curso", "precio": 50, "tipo": 13}]}, date(2026, 5, 5))
    assert g["oss"] == {"clase": "servicios", "pais": "EL"} and g["iva_oss"] == 6.5
    r = e.rectificar(f["numserie"], [{"concepto": "Devuelve una botella", "precio": -10, "tipo": 24}], hoy=date(2026, 5, 6))
    assert r["oss"] == f["oss"] and r["iva_oss"] == -2.4
    for cliente, o in ((NIKOS, {"clase": "bienes", "pais": "FR"}), (MARIE, {"clase": "bienes", "pais": "GR"})):
        with pytest.raises(NoSePuede, match="no coinciden"):
            e.emitir({"tipo": "F1", "cliente": cliente, "oss": o, "lineas": [{"concepto": "Cosa", "precio": 1, "tipo": 20}]}, date(2026, 5, 6))
    import xml.etree.ElementTree as ET

    lote = tmp_path / "lote.xml"
    lote.write_text(ET.tostring(vf.lote(e.emisor(), [x["xml"] for x in e.pendientes()]), encoding="unicode"))
    v = subprocess.run(["xmllint", "--nonet", "--noout", "--schema", str(ESQUEMAS / "SuministroLR.xsd"), str(lote)], capture_output=True, text=True)
    assert v.returncode == 0, v.stderr
    (tmp_path / "f.pdf").write_bytes(e.pdf(f["numserie"]))
    texto = subprocess.run(["pdftotext", "-layout", str(tmp_path / "f.pdf"), "-"], capture_output=True, text=True).stdout
    assert "IVA (EL): 24,00" in texto and "TOTAL 124,00" in texto and "IVA de EL" in texto
    # el 369 del trimestre: el país de consumo, con el código de la ventanilla única
    p = preparar(e.b, 2026, 2)
    assert sorted(p["m369"].filas) == [("bienes", "EL", 24), ("servicios", "EL", 13)] and p["m369"]["total"] == round(3 * 24 - 2.4 + 6.5, 2)
    assert [t for _, t in oss.titulos(p["m369"].resultado)] == ["Ventas a distancia de bienes a Grecia, IVA del 24 %", "Servicios a particulares a Grecia, IVA del 13 %"]
    paginas = oss.fichero_369(2026, 2, {"nif": "00000001R", "nombre": "Bar de Ejemplo"}, p["m369"].resultado).decode("latin-1")
    p04 = paginas[328 + 110 : 328 + 110 + 1423]
    p05 = paginas[328 + 110 + 1423 : 328 + 110 + 1423 + 1211]
    assert p04[221:223] == "EL" and p04[223:228] == "01300" and p04[228] == "R" and p05[9:11] == "EL" and p05[11:16] == "02400" and p05[16] == "S"


def test_corregir_el_cliente_de_una_venta_por_la_ventanilla_unica(e):
    """El cliente de una venta por la ventanilla única es un particular, con su documento: al corregirlo (la AEAT rechazó el registro) se
    le pedía un número de IVA válido, como a una empresa, y no había forma."""
    f = e.emitir({"tipo": "F1", "cliente": MARIE, "oss": {"clase": "bienes"}, "lineas": [{"concepto": "Cosa", "precio": 100, "tipo": 20}]}, date(2026, 5, 4))
    with e.b._db() as db:  # como si la AEAT lo hubiera rechazado
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE numserie = ?", (f["numserie"],))
    g = e.corregir(f["numserie"], {"nombre": "Marie Inventée Dupont"})
    assert g["destinatario"] == f["destinatario"] | {"nombre": "Marie Inventée Dupont"} and g["destinatario"]["particular"]
    xml = e.pendientes()[-1]["xml"]
    assert "<sf:NombreRazon>Marie Inventée Dupont</sf:NombreRazon><sf:IDOtro><sf:CodigoPais>FR</sf:CodigoPais><sf:IDType>04</sf:IDType>" in xml
    assert "<sf:ClaveRegimen>17</sf:ClaveRegimen>" in xml and e.comprobar_cadena() == []
    with e.b._db() as db:
        db.execute("UPDATE registros SET estado = 'Incorrecto' WHERE numserie = ?", (f["numserie"],))
    with pytest.raises(NoSePuede, match="no coinciden"):  # sigue siendo una venta a Francia, con el IVA de Francia
        e.corregir(f["numserie"], {"pais": "DE"})
    with pytest.raises(NoSePuede, match="es una empresa"):
        e.corregir(f["numserie"], {"nif": "FR11123456782"})


def test_la_simplificada_cuenta_el_iva_del_otro_pais(e):
    """El límite de la simplificada es con IVA: en la ventanilla única se miraba el total del registro, que va sin el del otro país."""
    datos = {"tipo": "F2", "oss": {"clase": "bienes", "pais": "FR"}}
    with pytest.raises(NoSePuede, match="simplificada no puede pasar"):
        e.emitir(datos | {"lineas": [{"concepto": "Lámpara", "precio": 390, "tipo": 20}]}, date(2026, 5, 4))  # 468 € con el IVA de Francia
    f = e.emitir(datos | {"lineas": [{"concepto": "Lámpara", "precio": 333.33, "tipo": 20}]}, date(2026, 5, 4))
    assert (f["total"], f["a_pagar"]) == (333.33, 400)


def test_rectificar_una_venta_por_la_ventanilla_unica(e, tmp_path):
    """No se podía: la pantalla solo ofrecía los tipos de IVA de aquí, y con ninguno la admitía el programa. Los de una rectificativa son los del país de la
    factura (`tiposDeLinea`, tal cual, con node), y la entera la deja a cero."""
    import json
    import re
    import shutil

    f = e.emitir({"tipo": "F1", "cliente": MARIE, "oss": {"clase": "bienes"}, "con_iva": True, "lineas": [{"concepto": "Taburete", "precio": 100, "tipo": 20}]}, date(2026, 5, 4))
    assert (f["total"], f["iva_oss"], f["a_pagar"]) == (83.33, 16.67, 100)  # también con el IVA de Francia dentro del precio
    r = e.rectificar(f["numserie"], [{"concepto": "Taburete", "precio": -83.33, "tipo": 20}], hoy=date(2026, 5, 5))
    assert (r["total"], r["iva_oss"], r["a_pagar"], r["oss"]) == (-83.33, -16.67, -100, f["oss"]) and e.rectificadas()[f["numserie"]]["total"] == 0
    assert "Con esta se devuelve" not in str(e.raro(r)) and "más de lo que se facturó (100,00 €)" in e.raro(r)[0]  # otra igual, ya de más
    if not shutil.which("node"):
        pytest.skip("hace falta node para ejecutar el guion de la página")
    pagina = (Path(oss.__file__).parent / "web" / "emitir.js").read_text(encoding="utf-8")
    guion = tmp_path / "tipos.js"
    guion.write_text(re.search(r"^function tiposDeLinea\(.*?^}\n", pagina, re.M | re.S)[0] + """
const { d, rectifica } = JSON.parse(require('fs').readFileSync(0, 'utf8')), tipos = () => 'los de aquí', $ = () => ({ oss: { value: '' }, oss_pais: { value: 'AT' } });
console.log(JSON.stringify(tiposDeLinea()));
""", encoding="utf-8")
    dice = lambda de: json.loads(subprocess.run(["node", str(guion)], input=json.dumps({"d": {"oss": {"FR": {"tipos": [20, 10, 5.5, 2.1]}}}, "rectifica": de}), capture_output=True, text=True, check=True).stdout)  # noqa: E731
    assert dice({"oss": f["oss"]}) == [["20", "20 (FR)"], ["10", "10 (FR)"], ["5.5", "5,5 (FR)"], ["2.1", "2,1 (FR)"]] and dice({"oss": None}) == dice(None) == "los de aquí"
