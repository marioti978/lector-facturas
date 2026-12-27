import sys
from datetime import date

import pytest

from facturas.banco import Banco
from facturas.bandeja import Bandeja
from facturas.ejemplo import crear as ejemplo
from facturas.tesoreria import historia, impuestos, plazo, prevision
from medicion.casos import CASOS, _modulo

from test_pantalla import b, meter, pedir  # noqa: F401

sys.path.insert(0, str(CASOS))


def extracto(meses):
    """Cada mes: 3.000 € del datáfono, 1.000 de un proveedor, 500 de traspaso propio y 200 a Hacienda. Saldo al final: 10.000."""
    filas, movs = [], []
    for mes in meses:
        movs += [(f"{mes}-05", "ON 31658-818 1011", 3000), (f"{mes}-10", "RECIBO PROVEEDOR INVENTADO", -1000),
                 (f"{mes}-12", "TRASPASO A CUENTA PERSONAL", -500), (f"{mes}-20", "IMPUESTOS AEAT MODELO 303", -200)]
    saldo = 10000 - sum(x[2] for x in movs)
    for fecha, texto, n in movs:
        saldo += n
        filas.append(f"{fecha};{texto};{n:.2f};{saldo:.2f}".replace(".", ","))
    return ("Fecha;Concepto;Importe;Saldo\n" + "\n".join(reversed(filas)) + "\n").encode()


def test_plazos():
    # el 30 de enero de 2027 es sábado: el plazo pasa al lunes 1 de febrero, como en «Inicio» (antes la previsión decía el sábado)
    assert [plazo(2026, t) for t in (1, 2, 3, 4)] == [date(2026, 4, 20), date(2026, 7, 20), date(2026, 10, 20), date(2027, 2, 1)]
    assert plazo(2025, 4) == date(2026, 1, 30) and plazo(2025, 1) == date(2025, 4, 21)  # un viernes se queda; el domingo 20 de abril, al lunes


def test_prevision(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    banco = Banco(b)
    banco.meter("e.csv", extracto(("2025-12", "2026-01", "2026-02", "2026-03")))
    assert banco.saldo() == (10000, "2026-03-20")
    # el traspaso es «personal» solo si alguien lo dice; Hacienda nunca cuenta en la media
    m = next(x for x in banco.ver()["movimientos"] if "TRASPASO" in x["texto"])
    banco.no_lleva(m["id"], "")
    h = b.hoja(2026)
    h["ingresos"] = {"1": [{"fecha": "2026-03-31", "numero": "Z", "hasta": "", "nif": "", "nombre": "", "base": "20000", "tipo": "10", "cuota": "", "retencion": ""}]}
    b.guardar_hoja(2026, h)
    p = prevision(b, hoy=date(2026, 3, 25), meses=2)
    assert p["base"]["entradas"] == 3000 and p["base"]["salidas"] == 1000 and p["base"]["personal"] == 500
    assert [x["mes"] for x in p["meses"]] == ["marzo de 2026", "abril de 2026", "mayo de 2026"]
    abril = p["meses"][1]
    assert [x["texto"] for x in abril["impuestos"]][0] == "Modelo 303 del 1T de 2026" and abril["impuestos"][0]["importe"] > 1500
    assert abril["saldo"] == round(p["meses"][0]["saldo"] + 3000 - 1000 - 500 - sum(x["importe"] for x in abril["impuestos"]), 2)
    # un saldo escrito más reciente manda
    p = prevision(b, hoy=date(2026, 3, 25), a_mano={"saldo": "1.000,00", "fecha": "2026-03-24", "colchon": "50000"})
    assert (p["saldo"], p["de"]) == (1000, "a mano") and any("reserva" in a or "negativo" in a for a in p["avisos"])


def test_un_saldo_sin_fecha_se_dice(tmp_path):
    """Escrito el saldo y no la fecha, seguía pidiendo el saldo con los 9.500 € a la vista. Y borrado el saldo, la fecha que quedaba lo dejaba en cero euros."""
    b = Bandeja(tmp_path)
    p = prevision(b, hoy=date(2026, 3, 25), a_mano={"saldo": "9.500", "fecha": ""})
    assert p["saldo"] is None and any("le falta la fecha" in a for a in p["avisos"])
    assert prevision(b, hoy=date(2026, 3, 25), a_mano={"saldo": "", "fecha": "2026-03-24"})["saldo"] is None
    assert any("no se entiende" in a for a in prevision(b, hoy=date(2026, 3, 25), a_mano={"saldo": "mil", "fecha": "2026-03-24"})["avisos"])


def test_los_meses_enteros_de_los_extractos():
    """Con octubre, noviembre y diciembre completos la media salía solo de noviembre, y con febrero y marzo no había ninguno."""
    def meses(primero, ultimo, hasta=None):
        movs = [{"id": i, "fecha": f, "texto": "ON 1", "importe": 10} for i, f in enumerate([primero, "2026-02-14", "2026-03-14", ultimo])]
        return (historia(movs, {}, date.fromisoformat(hasta or ultimo)) or {"meses": []})["meses"]
    assert meses("2026-02-02", "2026-03-31") == ["febrero de 2026", "marzo de 2026"]
    assert meses("2026-02-10", "2026-03-31") == ["marzo de 2026"] and meses("2026-02-02", "2026-03-20") == ["febrero de 2026"]
    assert meses("2026-02-02", "2026-03-31", "2026-03-20") == ["febrero de 2026"]  # con un saldo de antes, lo de después no se sabe


def test_un_traspaso_entre_las_cuentas_del_negocio_no_es_dinero_que_se_va(tmp_path):
    """Tres mil euros al mes de una cuenta a la otra: la previsión los restaba y no los sumaba en la otra, y la contabilidad los dejaba en la 555 y en la 550."""
    from facturas.partidas import llevar, sumas_y_saldos

    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    x, cuenta = Banco(b), "Cuenta;ES00 1111 2222 00 333333{}\nFecha;Concepto;Importe;Saldo\n"
    x.meter("cobros.csv", (cuenta.format("4444") + "".join(f"02/{m:02d}/2026;ON 31658;5000;{7000 + 2000 * m}\n10/{m:02d}/2026;TRASPASO PROPIO A PAGOS;-3000;{4000 + 2000 * m}\n" for m in (1, 2, 3))
                             + "31/03/2026;TRANSFERENCIA A MI NOMBRE;-400;9600\n").encode())
    x.meter("pagos.csv", (cuenta.format("5555") + "".join(f"11/{m:02d}/2026;TRASPASO PROPIO DE COBROS;3000;{2000 + 1000 * m}\n20/{m:02d}/2026;PROVEEDOR INVENTADO;-2000;{1000 * m}\n" for m in (1, 2, 3))
                            + "31/03/2026;DEVOLUCION RECIBO PROVEEDOR INVENTADO;2000;5000\n").encode())
    x.no_lleva(next(m["id"] for m in x.ver()["movimientos"] if "MI NOMBRE" in m["texto"]), "personal")
    p = prevision(b, hoy=date(2026, 4, 2), meses=1)
    assert (p["saldo"], p["de"]) == (14600, "extracto") and p["base"]["entradas"] == 5000 and p["base"]["personal"] == round(400 / 3, 2)
    assert p["base"]["salidas"] == round(4000 / 3, 2)  # el recibo de marzo lo devolvió el banco
    r = llevar(b, 2026)
    hay = {s["cuenta"]: round(s["debe"] - s["haber"], 2) for s in sumas_y_saldos(r["asientos"])}
    assert hay["572"] == 14600 and hay["555"] == 4000 and hay["550"] == 400 and not any("otra cuenta del negocio están" in a for a in r["avisos"])  # en la 555, los dos cargos por decir
    # sin el extracto de la otra cuenta no se ve entrar: se queda en la 555 y se dice por qué, en vez de volver a preguntar qué es
    x.quitar(next(e["id"] for e in x.ver()["extractos"] if e["fichero"] == "pagos.csv"))
    m = next(m for m in x.ver()["movimientos"] if "TRASPASO" in m["texto"])
    assert m["estado"] == "mirar" and m["propuesta"] == "traspaso"
    x.no_lleva(m["id"], "traspaso")
    r = llevar(b, 2026)
    assert any("3 traspasos a otra cuenta del negocio están en la 555 porque no hay extracto de esa cuenta" in a for a in r["avisos"]) and not any("hasta que se diga" in a for a in r["avisos"])


def test_lo_vencido_que_no_se_cuenta_se_dice(perfil, tmp_path):
    """La previsión parte del día del saldo: los trimestres vencidos y sin presentar no se restaban, ni se decía."""
    b = perfil("bar")
    aviso = lambda b: [a for a in prevision(b, hoy=date(2027, 1, 12), a_mano={"saldo": "1000", "fecha": "2027-01-11"})["avisos"] if a.startswith("Aquí no se cuentan")]  # noqa: E731
    assert aviso(b) == ["Aquí no se cuentan 6.084,11 € de impuestos del 1T de 2026, del 2T de 2026 y del 3T de 2026: vencieron, no constan como presentados y no se ven pagados en el "
                        "banco. Si los debes, réstalos."]
    # lo del 3T se ve pagado
    _modulo("bar").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    Banco(b).meter("e.csv", "Fecha;Concepto;Importe\n20/10/2026;AEAT MODELO 303;-267,00\n20/10/2026;AEAT MODELO 130;-1.653,62\n20/10/2026;AEAT MODELO 111;-345,00\n20/10/2026;AEAT MODELO 115;-570,00\n".encode())
    assert "3.248,49 € de impuestos del 1T de 2026 y del 2T de 2026:" in aviso(b)[0]


def test_sin_extracto_lo_pide(tmp_path):
    ejemplo(tmp_path)
    assert prevision(Bandeja(tmp_path))["saldo"] is None


def test_servidor_de_tesoreria(b, pedir):  # noqa: F811
    assert pedir("GET", "/tesoreria")[0] == 200 and pedir("GET", "/tesoreria.js")[0] == 200
    assert pedir("GET", "/api/tesoreria")[1]["saldo"] is None
    r = pedir("POST", "/api/tesoreria/guardar", {"saldo": "2.500", "fecha": "2026-12-01", "colchon": ""})[1]
    assert r["saldo"] == 2500 and b.tesoreria["saldo"] == "2.500"
    codigo, r = pedir("POST", "/api/tesoreria/guardar", {"saldo": "mil euros", "fecha": "2026-12-01", "colchon": ""})
    assert codigo == 409 and "«mil euros» no es un importe" in r["error"] and b.tesoreria["saldo"] == "2.500"
    assert pedir("POST", "/api/tesoreria/guardar", {"saldo": "1"}, **{"X-Facturas": ""})[0] == 403


@pytest.fixture(scope="module")
def perfil(tmp_path_factory):
    """La carpeta de un perfil de tests/casos, una vez para todas las pruebas que solo la leen."""
    hechas = {}

    def dar(nombre):
        if nombre not in hechas:
            _modulo(nombre).crear(tmp_path_factory.mktemp(nombre) / "c")
            hechas[nombre] = Bandeja(next(p for p in tmp_path_factory.getbasetemp().glob(f"{nombre}*/c")))
        return hechas[nombre]

    return dar


def lo_que_paga(b, desde, hoy, hasta):
    return {x["texto"].removeprefix("Modelo "): (x["fecha"], x["importe"], x["como"] or x["estimado"]) for x in impuestos(b, desde, hasta, hoy)[0]}


def test_una_sociedad_no_paga_el_130_sino_el_202(perfil):
    sale = lo_que_paga(perfil("sociedad"), date(2026, 9, 30), date(2027, 1, 5), date(2027, 2, 28))
    assert not any(x.startswith("130") for x in sale), sale
    assert sale["202 (2.º pago) de 2026"] == ("2026-10-20", 1800, False) and sale["202 (3.er pago) de 2026"] == ("2026-12-21", 1800, False)
    assert sale["303 del 4T de 2026"][:2] == ("2027-02-01", 11655)


def test_un_trimestre_recien_empezado_no_se_multiplica(perfil):
    b = perfil("sociedad")
    sale = lo_que_paga(b, date(2026, 6, 28), date(2026, 7, 3), date(2026, 10, 31))
    # con dos días de julio, lo que ya hay apuntado salía multiplicado por cuarenta: se cuenta lo del trimestre anterior
    assert sale["303 del 2T de 2026"] == ("2026-07-20", 9555, False)
    assert sale["303 del 3T de 2026"] == ("2026-10-20", 9555, "como el del 2T de 2026")
    assert sale["111 del 3T de 2026"][1:] == (1800, "como el del 2T de 2026")
    # a mitad del trimestre, lo que va, estirado; el alquiler y las nóminas, los de siempre
    sale = lo_que_paga(b, date(2026, 3, 31), date(2026, 5, 16), date(2026, 7, 31))
    assert sale["303 del 2T de 2026"] == ("2026-07-20", round(9555 * 91 / 45, 2), True) and sale["115 del 2T de 2026"][1:] == (855, "como el del 1T de 2026")


def test_las_ventas_que_se_apuntan_al_acabar_el_trimestre(tmp_path):
    """A mitad de diciembre, sin ninguna venta apuntada del 4T, no salía ningún impuesto en la previsión."""
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    h = b.hoja(2026)
    h["ingresos"] = {"3": [{"fecha": "2026-09-30", "numero": "Z", "hasta": "", "nif": "", "nombre": "", "base": "20000", "tipo": "10", "cuota": "", "retencion": ""}]}
    b.guardar_hoja(2026, h)
    sale = lo_que_paga(b, date(2026, 11, 30), date(2026, 12, 15), date(2027, 2, 28))
    assert sale["303 del 4T de 2026"][2] == "como el del 3T de 2026" and sale["303 del 4T de 2026"][1] > 1500


def test_en_modulos_el_pago_es_el_mismo_desde_el_primer_dia(perfil):
    sale = lo_que_paga(perfil("modulos_bar"), date(2026, 3, 31), date(2026, 5, 20), date(2026, 7, 31))
    assert sale["131 del 2T de 2026"] == ("2026-07-20", 184.52, False)  # salía por casi el doble: 184,52 entre los días que iban
    # un año sin las unidades escritas todavía: como el último
    sale = lo_que_paga(perfil("modulos_bar"), date(2026, 12, 31), date(2027, 1, 20), date(2027, 4, 30))
    assert sale["131 del 1T de 2027"] == ("2027-04-20", 169.55, "como el del 4T de 2026")


def test_con_el_sii_cada_mes_tiene_su_plazo(tmp_path):
    _modulo("sociedad").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    h = b.hoja(2026)
    h["datos"]["sii"] = "1"
    fila = {"numero": "Z", "hasta": "", "nif": "", "nombre": "", "base": "30000", "tipo": "21", "cuota": "", "retencion": ""}
    h["ingresos"] = {str(t): [fila | {"fecha": f"2026-{m:02d}-28", "numero": f"Z{m}"} for m in range(3 * t - 2, 3 * t + 1)] for t in (1, 2, 3)}
    b.guardar_hoja(2026, h)
    sale = lo_que_paga(b, date(2026, 6, 28), date(2026, 8, 5), date(2026, 10, 31))
    del_303 = {k: x for k, x in sale.items() if k.startswith("303")}
    # junio y julio ya han acabado; agosto acaba de empezar y septiembre aún no: como el último
    assert {k: (x[0], x[2]) for k, x in del_303.items()} == {
        "303 de mayo de 2026": ("2026-06-30", False), "303 de junio de 2026": ("2026-07-30", False), "303 de julio de 2026": ("2026-08-31", False),
        "303 de agosto de 2026": ("2026-09-30", "como el de julio de 2026"), "303 de septiembre de 2026": ("2026-10-30", "como el de julio de 2026")}
    assert del_303["303 de agosto de 2026"][1] == del_303["303 de julio de 2026"][1] > 0
    assert sale["111 del 3T de 2026"][0] == "2026-10-20"  # los demás, por trimestres
