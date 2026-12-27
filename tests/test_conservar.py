"""Hasta cuándo se guardan los datos de un cliente, entregárselos y borrarlos (solo pasado el plazo o entregado y sin cambios)."""

import http.client
import json
import subprocess
import sys
import threading
import zipfile
from datetime import date

import pytest

from facturas import conservar as C
from facturas.bandeja import Bandeja
from facturas.ejemplo import pdf
from facturas.pantalla import servidor

BUENA = {
    "emisor": "Ejemplo SL",
    "nif_emisor": "B12345674",
    "numero_factura": "F-0012",
    "fecha": "2025-02-03",
    "iva": [{"tipo": 10, "base": 1000, "cuota": 100}],
    "recargo": 0,
    "retencion": 0,
    "total": 1100,
}


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "clientes" / "bar")
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    (b.carpeta / "uno.pdf").write_bytes(pdf([(50, 700, 12, "Factura uno")]))
    ((clave, f),) = b.nuevas()
    b.guardar(
        clave,
        f,
        "Factura",
        {
            "leido": BUENA,
            "contraste": None,
            "visto": False,
            "escaneo": False,
            "coste": 0,
        },
    )
    return b


def test_plazo_seis_años_desde_el_ultimo(b):
    assert C.plazo(b)["hasta"] == date(2031, 12, 31)  # factura de 2025
    b.guardar_hoja(2026, b.hoja(2026) | {"ingresos": {"1": [{"importe": 10}]}})
    assert C.plazo(b)["hasta"] == date(2032, 12, 31)
    b.otros_presentados = {2027: {"347": "2028-02-20"}}  # solo consta que se presentó: también cuenta
    assert C.plazo(b)["hasta"] == date(2033, 12, 31)
    b.otros_presentados = {}
    # un ordenador comprado en 2026 al 26 %: se amortiza hasta noviembre de 2029, y con él se alarga el plazo
    b.bienes = {
        "version": 1,
        "lista": [
            {
                "clase": "informatica",
                "fecha": "2026-01-01",
                "valor": "1000",
                "porcentaje": "26",
            }
        ],
    }
    assert C.plazo(b)["hasta"] == date(2035, 12, 31)
    # y se dice por qué: sin eso, un plazo tan largo en un negocio que acaba de empezar parece un error
    assert C.plazo(b)["avisos"][1:] == ["El último asiento será el de 2029: hasta entonces se amortiza algún bien de los de «Bienes de inversión»."]
    b.guardar_hoja(2026, b.hoja(2026) | {"datos": {"forma": "sociedad"}})
    assert "bases imponibles negativas" in C.plazo(b)["avisos"][1]


def test_entregar_y_abrir_lo_entregado(b, tmp_path):
    from facturas import copias

    copias.hacer(b, "prueba")
    b.terceros = {"version": 1, "perceptores": {"00000001R": {"2026": {"clave": "A"}}}}
    b.otros_presentados = {2025: {"190": "2026-01-20"}}
    (b.carpeta / "Del cliente").mkdir()
    (b.carpeta / "Del cliente" / "extracto.csv").write_text("x")
    with pytest.raises(C.NoSePuede, match="fuera"):
        C.entregar(b, b.carpeta / "dentro.zip")
    with pytest.raises(C.NoSePuede, match=".zip"):
        C.entregar(b, tmp_path / "entrega.tar")
    r = C.entregar(b, tmp_path / "entrega.zip")
    with pytest.raises(C.NoSePuede, match="Ya existe"):
        C.entregar(b, tmp_path / "entrega.zip")
    z = zipfile.ZipFile(r["fichero"])
    nombres = set(z.namelist())
    assert {f.rsplit("/", 1)[-1] for f in nombres} >= {"terceros.json", "otros-presentados.json"}
    assert {
        "uno.pdf",
        "Del cliente/extracto.csv",
        ".facturas/facturas.db",
        ".facturas/negocio.json",
        "tablas/facturas.csv",
        "LEEME.txt",
    } <= nombres
    assert not any(
        "copias" in n or "entregas" in n or n.endswith("-wal") for n in nombres
    )
    assert "31/12/2031" in z.read("LEEME.txt").decode() and z.read(
        "tablas/facturas.csv"
    ).startswith("\ufeff".encode())
    assert (tmp_path / "entrega.zip").stat().st_mode & 0o777 == 0o600
    assert [e["fichero"] for e in C.entregas(b)] == ["entrega.zip"]
    # lo entregado abre igual en el programa
    z.extractall(tmp_path / "abierta")
    otra = Bandeja(tmp_path / "abierta")
    assert otra.negocio == b.negocio and [x["id"] for x in otra.todas()] == [
        x["id"] for x in b.todas()
    ]


def test_cuando_se_puede_borrar(b, tmp_path):
    puede, porque = C.se_puede_borrar(b, hoy=date(2026, 12, 19))
    assert not puede and "31/12/2031" in porque and "entregárselo" in porque
    assert C.se_puede_borrar(b, hoy=date(2032, 1, 1))[0]  # pasado el plazo
    C.entregar(b, tmp_path / "e1.zip")
    assert C.se_puede_borrar(b, hoy=date(2026, 12, 19)) == (
        True,
        f"Entregado el {date.today().isoformat()} y sin cambios desde entonces.",
    )
    (b.carpeta / "trimestres").mkdir()
    (b.carpeta / "trimestres" / "4T 2026.xlsx").write_bytes(
        b"rehecho"
    )  # lo preparado se rehace: no cuenta como cambio
    assert C.se_puede_borrar(b, hoy=date(2026, 12, 19))[0]
    b.guardar_hoja(
        2026, b.hoja(2026) | {"ingresos": {"1": [{"importe": 10}]}}
    )  # algo nuevo: hay que entregarlo otra vez
    puede, porque = C.se_puede_borrar(b, hoy=date(2026, 12, 19))
    assert not puede and "otra vez" in porque
    C.entregar(b, tmp_path / "e2.zip")
    assert C.se_puede_borrar(b, hoy=date(2026, 12, 19))[0]
    (b.carpeta / "fotos de las vacaciones").mkdir()  # no parece solo del cliente
    assert "otras carpetas" in C.se_puede_borrar(b, hoy=date(2026, 12, 19))[1]
    (b.carpeta / "fotos de las vacaciones").rmdir()
    assert (
        C.borrar(b, hoy=date(2026, 12, 19)).startswith("Entregado")
        and not b.carpeta.exists()
    )


def test_preparar_lo_de_la_sede_no_es_cambiar_los_datos(b, tmp_path):
    """Lo que se apunta de lo preparado («preparado.json») contaba como un cambio: después de entregar los datos bastaba con preparar un trimestre para no poder borrarlos."""
    from facturas import cuentas

    cuentas.preparar(b, 2025, 4)
    C.entregar(b, tmp_path / "e.zip")
    cuentas.ficheros(b, 2025, 4)
    cuentas.ficheros_anual(b, 2025)
    assert (b.datos / "preparado.json").exists() and C.se_puede_borrar(b, hoy=date(2026, 12, 19)) == (True, f"Entregado el {date.today().isoformat()} y sin cambios desde entonces.")


def test_volver_a_una_copia_no_olvida_lo_entregado(b, tmp_path):
    """Que se le dieron los datos al cliente ya está hecho: al volver a una copia de antes desaparecía el apunte."""
    from facturas import copias

    ident = copias.hacer(b, "antes de entregar")
    C.entregar(b, tmp_path / "e.zip")
    copias.volver(b, ident)
    assert [e["fichero"] for e in C.entregas(b)] == ["e.zip"] and C.se_puede_borrar(b, hoy=date(2026, 12, 19))[0]


def test_no_se_borra_con_verifactu_pendiente(b):
    from facturas.emitir import Emision

    Emision(b)
    with b._db() as db:
        db.execute(
            "INSERT INTO registros (n, clase, numserie, fecha, xml, huella, estado) VALUES (1, 'alta', 'F1', '2026-01-01', '', 'x', 'pendiente')"
        )
    puede, porque = C.se_puede_borrar(b, hoy=date(2040, 1, 1))
    assert not puede and "VERI*FACTU" in porque
    with pytest.raises(C.NoSePuede):
        C.borrar(b, hoy=date(2040, 1, 1))
    assert b.carpeta.exists()


def test_lo_que_no_es_un_cliente_no_se_borra(tmp_path):
    otra = Bandeja(tmp_path / "otra")
    assert C.se_puede_borrar(otra)[0] is False
    r = subprocess.run(
        [sys.executable, "-m", "facturas", "borrar", str(tmp_path / "suelta")],
        capture_output=True,
        text=True,
    )
    (tmp_path / "suelta").mkdir()
    r = subprocess.run(
        [sys.executable, "-m", "facturas", "borrar", str(tmp_path / "suelta")],
        capture_output=True,
        text=True,
    )
    assert (
        r.returncode != 0
        and "no es la carpeta de un cliente" in r.stderr
        and not (tmp_path / "suelta" / ".facturas").exists()
    )


def test_borrar_solo_en_persona(b, tmp_path):
    C.entregar(b, tmp_path / "e.zip")
    r = subprocess.run(
        [sys.executable, "-m", "facturas", "borrar", str(b.carpeta)],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    assert r.returncode != 0 and "terminal" in r.stderr and b.carpeta.exists()
    r = subprocess.run(
        [
            sys.executable,
            "-m",
            "facturas",
            "entregar",
            str(b.carpeta),
            str(tmp_path / "e2.zip"),
        ],
        capture_output=True,
        text=True,
    )
    assert (
        r.returncode == 0 and "SHA-256" in r.stdout and (tmp_path / "e2.zip").exists()
    )


def test_pantalla(b):
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def pedir(metodo, ruta, **cab):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request(
            metodo, ruta, "{}" if metodo == "POST" else None, {"X-Facturas": "1", **cab}
        )
        r = c.getresponse()
        return r.status, json.loads(r.read())

    try:
        assert pedir("GET", "/api/conservar")[1] == {
            "hasta": "2031-12-31",
            "avisos": C.plazo(b)["avisos"],
            "entregas": [],
        }
        assert pedir("POST", "/api/entregar", **{"X-Facturas": ""})[0] == 403
        codigo, r = pedir("POST", "/api/entregar")
        assert (
            codigo == 200
            and r["fichero"] == f"bar - entrega {date.today().isoformat()}.zip"
            and r["carpeta"] == str(b.carpeta.parent)
        )
        assert (
            pedir("POST", "/api/entregar")[1]["fichero"].endswith(" (1).zip")
            and len(pedir("GET", "/api/conservar")[1]["entregas"]) == 2
        )
    finally:
        s.shutdown()
        s.server_close()


def test_lo_de_otro_negocio_que_esta_dentro_no_es_de_este(b, tmp_path):
    """Con la carpeta de un cliente metida en la de otro, se ofrecía leer sus facturas como si fueran de este y, al entregarle sus datos, se le daban también los de aquel."""
    otro, suya = Bandeja(b.carpeta / "Otro cliente"), b.carpeta / "2026" / "01 Enero"
    otro.negocio = {"nombre": "Otro", "nif": "00000002W"}
    suya.mkdir(parents=True)
    for n, donde in enumerate((otro.carpeta, otro.carpeta / "2026", suya)):
        donde.mkdir(exist_ok=True)
        (donde / f"factura {n}.pdf").write_bytes(b"%PDF-1.4 " + str(n).encode())
    assert b.de_dentro() == {"cuantas": 1, "donde": ["2026/01 Enero"]}
    b.leer_las_de_dentro()
    assert [f.name for _, f in b.nuevas() if f.parent != b.carpeta] == ["factura 2.pdf"]
    C.entregar(b, tmp_path / "e.zip")
    dentro = zipfile.ZipFile(tmp_path / "e.zip").namelist()
    assert "2026/01 Enero/factura 2.pdf" in dentro and not [x for x in dentro if x.startswith("Otro cliente")]
    otro.negocio = b.negocio  # la del mismo negocio, que empezó a llevarse en una carpeta de dentro, sí es suya
    assert b.de_dentro()["cuantas"] == 0 and {f.name for _, f in b.nuevas() if f.parent != b.carpeta} == {f"factura {n}.pdf" for n in range(3)}


def test_al_borrar_un_cliente_no_queda_ni_donde_estaba(b, tmp_path, monkeypatch, capsys):
    """La lista del despacho guarda de quién era cada carpeta que se quita, para que no la abra cualquiera; de la que se borra, no hace falta."""
    import argparse

    from facturas import __main__ as ordenes
    from facturas.despacho import Despacho

    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar", b.carpeta)
    C.entregar(b, tmp_path / "e.zip")
    monkeypatch.setattr(sys, "stdin", type("Terminal", (), {"isatty": lambda yo: True})())
    monkeypatch.setattr("builtins.input", lambda _: b.negocio["nombre"])
    ordenes.borrar(argparse.Namespace(carpeta=b.carpeta, despacho=d.fichero))
    assert not b.carpeta.exists() and "Borrado." in capsys.readouterr().out
    assert d.clientes() == [] and str(b.carpeta) not in d.fichero.read_text() and d.reservadas() == set()
