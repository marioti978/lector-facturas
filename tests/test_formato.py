"""El formato de los datos de una carpeta: se pone al día con copia antes, y una carpeta de un programa más nuevo no se abre."""
import sqlite3
from contextlib import closing

import pytest

from facturas import copias, formato
from facturas.bandeja import Bandeja


def _version(carpeta):
    with closing(sqlite3.connect(carpeta / ".facturas" / "facturas.db")) as db:
        return db.execute("PRAGMA user_version").fetchone()[0]


def _poner(carpeta, n):
    with closing(sqlite3.connect(carpeta / ".facturas" / "facturas.db")) as db:
        db.execute(f"PRAGMA user_version = {n}")
        db.commit()


def test_carpeta_nueva_y_de_antes(tmp_path):
    for c in ("nueva", "vieja"):
        (tmp_path / c).mkdir()
    b = Bandeja(tmp_path / "nueva")
    assert _version(tmp_path / "nueva") == formato.FORMATO and copias.lista(b) == []  # sin datos, sin copia
    vieja = tmp_path / "vieja"
    b = Bandeja(vieja)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    _poner(vieja, 0)  # como las carpetas de antes de haber número
    b = Bandeja(vieja)
    assert _version(vieja) == formato.FORMATO and copias.lista(b)[0]["motivo"].startswith("antes de poner los datos al día")


def test_las_migraciones_van_por_orden(tmp_path, monkeypatch):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    hechas, una, otra = [], formato.FORMATO + 1, formato.FORMATO + 2
    monkeypatch.setattr(formato, "FORMATO", otra)
    monkeypatch.setitem(formato.MIGRACIONES, una, lambda b, db: hechas.append(una) or db.execute("ALTER TABLE facturas ADD COLUMN nota TEXT"))
    monkeypatch.setitem(formato.MIGRACIONES, otra, lambda b, db: hechas.append(otra))
    assert formato.poner_al_dia(b) == [una, otra] and hechas == [una, otra] and _version(tmp_path) == otra
    with b._db() as db:
        assert "nota" in [c[1] for c in db.execute("PRAGMA table_info(facturas)")]


def test_una_migracion_que_falla_no_deja_nada_a_medias(tmp_path, monkeypatch):
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    monkeypatch.setattr(formato, "FORMATO", (sigue := formato.FORMATO + 1))

    def rota(b, db):
        db.execute("ALTER TABLE facturas ADD COLUMN nota TEXT")
        raise RuntimeError("a medias")

    monkeypatch.setitem(formato.MIGRACIONES, sigue, rota)
    with pytest.raises(RuntimeError):
        formato.poner_al_dia(b)
    assert _version(tmp_path) == sigue - 1
    with b._db() as db:
        assert "nota" not in [c[1] for c in db.execute("PRAGMA table_info(facturas)")]


def test_una_carpeta_de_un_programa_mas_nuevo_no_se_abre(tmp_path):
    Bandeja(tmp_path)
    _poner(tmp_path, formato.FORMATO + 1)
    with pytest.raises(formato.CarpetaNueva, match="versión más nueva"):
        Bandeja(tmp_path)


def test_dos_que_la_abren_a_la_vez_la_ponen_al_dia_una_vez(tmp_path, monkeypatch):
    """La puerta y el tablero, o dos ordenadores, abren la misma carpeta el día que se estrena la versión: la segunda esperaba y repetía los cambios sobre lo ya cambiado."""
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    hechas, sigue, de_verdad = [], formato.FORMATO + 1, copias.hacer
    monkeypatch.setitem(formato.MIGRACIONES, sigue, lambda b, db: hechas.append(sigue) or db.execute("ALTER TABLE facturas ADD COLUMN nota TEXT"))

    def mientras_otra(b, motivo):
        monkeypatch.setattr(copias, "hacer", de_verdad)
        assert formato.poner_al_dia(b) == [sigue]
        return de_verdad(b, motivo)
    monkeypatch.setattr(copias, "hacer", mientras_otra)
    monkeypatch.setattr(formato, "FORMATO", sigue)
    assert formato.poner_al_dia(b) == [] and hechas == [sigue] and _version(tmp_path) == sigue


def test_lo_de_la_version_publicada_se_abre_con_copia_y_ella_no_abre_lo_de_ahora(tmp_path):
    """La 0.3 (formato 1) no entiende lo que se guarda ahora: emitía con el IVA encima un presupuesto escrito con el IVA dentro y, al guardar un trimestre, borraba lo que no conoce."""
    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 3, "datos": {"epigrafe": "673.2"}})
    _poner(tmp_path, 1)
    b = Bandeja(tmp_path)
    assert _version(tmp_path) == formato.FORMATO > 1 and [c["motivo"][:35] for c in copias.lista(b)] == ["antes de poner los datos al día (fo"]
    assert b.hoja(2026) == {"version": 3, "ingresos": {}, "otros": {}, "tratos": {}, "datos": {"epigrafe": "673.2"}} and b.negocio["nombre"] == "Bar"
    Bandeja(tmp_path)
    assert len(copias.lista(b)) == 1  # una vez
