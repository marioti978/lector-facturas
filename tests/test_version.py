import pytest
"""Una sola versión del programa, con lo que cambia en cada una; la puerta enseña lo nuevo una vez al estrenarla."""
import subprocess
import sys
from datetime import date

from facturas import version
from facturas.version import CAMBIOS, NOMBRE, VERSION, novedades, por_ver


def test_cambios_bien_escritos():
    numeros = [v for v, _, _ in CAMBIOS]
    assert VERSION == numeros[0] and all(version.valida(v) for v in numeros)
    claves = [version._clave(v) for v in numeros]
    assert claves == sorted(claves, reverse=True) and len(set(claves)) == len(claves)  # de la más nueva a la más vieja, sin repetir
    fechas = [date.fromisoformat(f) for _, f, _ in CAMBIOS]
    assert fechas == sorted(fechas, reverse=True)
    assert all(c and all(isinstance(x, str) and x.strip() for x in c) for _, _, c in CAMBIOS)


def test_la_misma_version_en_todo():
    """Registros VERI*FACTU, declaración, ficheros de la AEAT, fallos y agente: la misma, de un solo sitio."""
    from facturas import declaracion, emitir, mcp

    assert emitir.VERSION is VERSION and declaracion.VERSION is VERSION and mcp.VERSION is VERSION
    assert dict((n, x) for n, _, x in declaracion.apartados())["1.c"] == VERSION
    assert (declaracion.NOMBRE, declaracion.CODIGO) == (version.NOMBRE, version.CODIGO)


def test_novedades(monkeypatch):
    monkeypatch.setattr(version, "CAMBIOS", (("1.10", "2027-03-01", ("c",)), ("1.2", "2027-02-01", ("b",)), ("0.1", "2026-12-19", ("a",))))
    assert [v for v, _, _ in version.novedades("1.2")] == ["1.10"]  # 1.10 va después de 1.2, no antes
    assert [v for v, _, _ in version.novedades("0.1")] == ["1.10", "1.2"]
    assert len(version.novedades()) == 3 and len(version.novedades("basura")) == 3


def test_por_ver_una_vez(programa, monkeypatch):
    assert por_ver() == []  # la primera vez que se abre en este ordenador, todo es nuevo: no se enseña nada
    assert (programa / "version.json").stat().st_mode & 0o777 == 0o600
    assert por_ver() == []
    monkeypatch.setattr(version, "CAMBIOS", (("9.0", "2030-01-01", ("algo nuevo",)),) + CAMBIOS)
    monkeypatch.setattr(version, "VERSION", "9.0")
    assert por_ver() == [("9.0", "2030-01-01", ("algo nuevo",))]
    assert por_ver() == []  # ya visto


def test_puerta_y_orden(tmp_path):
    from facturas.lanzador import Lanzador

    v = Lanzador(tmp_path / "despacho.json").ver()
    assert v["version"] == VERSION and v["novedades"] == []
    r = subprocess.run([sys.executable, "-m", "facturas", "version", "--todas"], capture_output=True, text=True, check=True)
    assert r.stdout.startswith(f"{NOMBRE} {VERSION}, del ") and "SIN SUSCRIBIR" in r.stdout and f"Versión {VERSION} (" in r.stdout
    assert subprocess.run([sys.executable, "-m", "facturas", "--version"], capture_output=True, text=True).stdout.strip() == f"{NOMBRE} {VERSION}"


def test_la_misma_frase_de_borrador_en_todo(tmp_path):
    """«No es asesoría y aquí no se presenta nada»: la misma frase, de un solo sitio, en las pantallas con impuestos y en los Excel."""
    from pathlib import Path

    from facturas.version import AVISO

    web = Path(version.__file__).parent / "web"
    for pagina in ("trimestre.html", "anual.html", "contabilidad.html"):
        assert AVISO in (web / pagina).read_text(), pagina
    fuentes = Path(version.__file__).parent
    for modulo in ("libros", "anual", "enlace", "partidas_excel", "cuentas_anuales", "mcp", "pantalla", "__main__"):
        assert "AVISO" in (fuentes / f"{modulo}.py").read_text(), modulo
    # ninguna frase suelta de las de antes
    for f in [*fuentes.glob("*.py"), *web.glob("*.html"), *web.glob("*.js")]:
        texto = f.read_text()
        assert "no es asesoría." not in texto.lower() and "no asesoría" not in texto and "Borrador para revisar con la gestoría" not in texto, f.name


def test_caducidad(monkeypatch, tmp_path):
    from datetime import date

    from facturas.version import Caducada, caducidad, comprobar, vale_hasta

    monkeypatch.setattr(version, "FECHA", "2026-08-31")
    assert vale_hasta() == date(2027, 2, 28)  # seis meses, el último día si el mes es más corto
    assert caducidad(date(2027, 1, 28)) is None and "vale hasta el 28-02-2027" in caducidad(date(2027, 1, 29))
    comprobar(date(2027, 2, 28))  # el último día aún vale
    with pytest.raises(Caducada):
        comprobar(date(2027, 3, 1))
    assert "caducó" in caducidad(date(2027, 3, 1))


def test_que_la_version_caduca_se_dice_una_vez_y_solo_impide_presentar_cuando_ya_ha_caducado(monkeypatch, tmp_path):
    """Un mes antes salía dos veces en los pasos, una de ellas con «Impide presentar el trimestre», y en «la sede» y «la AEAT» para quien empieza."""
    from datetime import date, timedelta

    from facturas import para_decidir, pasos
    from facturas.bandeja import Bandeja

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    for hace, gravedad, dice in ((170, "revisa", "Actualiza el programa antes del "), (400, "antes", "Este programa es de una versión que valía hasta el ")):
        monkeypatch.setattr(version, "FECHA", (date.today() - timedelta(days=hace)).isoformat())
        suya, = [c for c in para_decidir.ver(b)["cosas"] if c["titulo"].startswith("Esta versión de")]
        assert (suya["gravedad"], suya["enlace"]) == (gravedad, "/ayuda#actualizar")
        paso, = [x for x in pasos.ver(b)["pasos"] if x["titulo"].startswith(("Actualiza el programa", "Este programa es de"))]
        assert dice in paso["titulo"] and "la sede" not in paso["titulo"] and paso["detalle"] == ("Impide presentar el trimestre." if gravedad == "antes" else "")


def test_caducada_no_saca_ficheros_para_la_sede(monkeypatch, tmp_path):
    from facturas import ficheros_aeat
    from facturas.bandeja import Bandeja

    monkeypatch.setattr(version, "FECHA", "2020-01-01")
    hechos, problemas = ficheros_aeat.hacer(Bandeja(tmp_path), 2026, 1)
    assert hechos == {} and "caducó" in problemas[0]


def test_version_vigente():
    """La versión de verdad (la de arriba de CAMBIOS) no ha caducado. Si falla, saca otra versión: añade arriba de `CAMBIOS` su número,
    la fecha de hoy y lo que cambia. Un mes antes, solo aviso."""
    import warnings
    from datetime import date

    fecha = CAMBIOS[0][1]
    fin = version.vale_hasta(fecha)
    quedan = (fin - date.today()).days
    assert quedan >= 0, (f"La versión {VERSION} ({fecha}) caducó el {fin}: con ella el programa ya no saca ficheros para la sede ni manda "
                         "el SII. Saca otra: añade arriba de version.CAMBIOS su número, la fecha de hoy y lo que cambia.")
    if quedan <= version.AVISO_DIAS:
        warnings.warn(f"La versión {VERSION} caduca el {fin} (quedan {quedan} días): saca otra antes.", stacklevel=1)
