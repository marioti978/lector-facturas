"""Copias de los datos de un cliente y vuelta atrás, sin deshacer nunca lo emitido con VERI*FACTU."""
from datetime import date, datetime, timedelta

import pytest

from facturas import copias
from facturas.bandeja import Bandeja
from facturas.cuentas import Viejo, guardar
from facturas.ejemplo import crear as ejemplo
from facturas.emitir import Emision
from test_trimestre import crudo


@pytest.fixture
def b(tmp_path):
    ejemplo(tmp_path)
    b = Bandeja(tmp_path)
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1"}
    return b


def _emitir(b, precio):
    return Emision(b).emitir({"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": precio, "tipo": 10}]}, date(2026, 12, 17))


def test_otra_ventana_abierta_no_pisa_lo_que_vuelve_de_la_copia(b):
    """La hoja volvía con su número de versión de entonces: una ventana que seguía abierta podía tener el mismo, y guardaba encima sin avisar lo que se había deshecho."""
    def escribe(version, base):
        return guardar(b, 2026, 1, version, crudo([{"fecha": "2026-01-31", "base": base, "tipo": "10"}]))
    copia = copias.hacer(b, "prueba")
    escribe(b.hoja(2026)["version"], "111")
    abierta = b.hoja(2026)["version"]  # la que tiene la otra ventana
    copias.volver(b, copia)
    escribe(b.hoja(2026)["version"], "300")
    with pytest.raises(Viejo):
        escribe(abierta, "222")
    assert b.hoja(2026)["ingresos"]["1"][0]["base"] == "300"


def test_volver_deshace_todo_menos_lo_emitido(b):
    _emitir(b, 10)
    una = b.todas()[0]
    copia = copias.hacer(b, "prueba")
    # después de la copia: se escribe, se aprueba una factura y se emite otra
    guardar(b, 2026, 1, b.hoja(2026)["version"], crudo([{"fecha": "2026-01-31", "base": "1000", "tipo": "10"}]))
    b.decidir(una["id"], "aprobada", una["datos"])
    _emitir(b, 20)
    antes = copias.volver(b, copia)
    assert b.hoja(2026).get("ingresos", {}).get("1", []) == [] and next(f for f in b.todas() if f["id"] == una["id"])["estado"] == una["estado"]
    e = Emision(b)
    assert len(e.todas()) == 2 and e.comprobar_cadena() == []  # lo emitido sigue, y la cadena de registros, entera
    # volver también se deshace: la copia de «antes de volver» tiene lo de después
    copias.volver(b, antes)
    assert b.hoja(2026)["ingresos"]["1"][0]["base"] == "1000" and next(f for f in b.todas() if f["id"] == una["id"])["estado"] == "aprobada"
    assert [c["motivo"] for c in copias.lista(b)][:2] == [f"antes de volver a la copia del {datetime.fromisoformat(copias.lista(b)[1]['cuando']):%d/%m/%Y %H:%M}", copias.lista(b)[1]["motivo"]]


def test_una_al_dia_y_solo_las_ultimas(b, monkeypatch):
    assert copias.del_dia(b) and copias.del_dia(b) is None
    assert copias.del_dia(b, ahora=datetime.now() + timedelta(days=1))
    monkeypatch.setattr(copias, "GUARDAR", 3)
    for i in range(5):
        copias.hacer(b, f"n{i}")
    assert [c["motivo"] for c in copias.lista(b)] == ["n4", "n3", "copia del día"]  # las últimas y cómo empezó el día
    with pytest.raises(copias.NoSePuede):
        copias.volver(b, "../../etc")
    assert not any(p.name == "paginas" for c in copias.lista(b) for p in (b.datos / "copias" / c["id"]).iterdir())


def test_los_datos_del_cliente_solo_para_su_dueño(tmp_path):
    import os

    vieja = os.umask(0o022)
    try:
        b = Bandeja(tmp_path)
        b.negocio = {"nombre": "Bar", "nif": "00000001R"}
        b.guardar_hoja(2026, {"version": 1})
    finally:
        os.umask(vieja)
    assert {oct(f.stat().st_mode & 0o777) for f in (b.datos / "negocio.json", b.datos / "apuntes-2026.json")} == {"0o600"}


def test_con_una_mascara_abierta_nada_del_cliente_queda_a_la_vista(tmp_path, programa):
    """Con umask 022 (lo normal en Linux), lo que escribe el programa no lo puede leer otro usuario del ordenador: cada fichero es 0600
    o está dentro de una carpeta 0700 (la de datos, las copias, la de los Excel)."""
    import os
    import stat

    from facturas.cuentas import ficheros

    vieja = os.umask(0o022)
    try:
        ejemplo.de_verdad(tmp_path)
        b = Bandeja(tmp_path)
        e = Emision(b)
        e.ajustes = {"direccion": "Calle Inventada, 1"}
        _emitir(b, 10)
        guardar(b, 2026, 1, b.hoja(2026)["version"], crudo([{"fecha": "2026-01-31", "base": "1000", "tipo": "10"}]))
        ficheros(b, 2026, 1)
        copias.hacer(b, "prueba")
    finally:
        os.umask(vieja)

    def abierto(p):
        return p.stat().st_mode & (stat.S_IRWXG | stat.S_IRWXO)

    for carpeta in (b.datos, b.datos / "copias", tmp_path / "trimestres"):
        assert not abierto(carpeta), carpeta
    for f in [b.datos / "facturas.db", *(b.datos / "copias").rglob("*"), programa / "obligados.json"]:
        assert not abierto(f), f


def test_borrar_las_viejas_no_falla_si_otra_peticion_ya_las_ha_borrado(b, monkeypatch):
    """Dos copias a la vez (dos peticiones de la pantalla) quitan las mismas viejas: la que llega segunda ya no las encuentra, y antes
    fallaba con un error 500 después de haber hecho su copia."""
    monkeypatch.setattr(copias, "GUARDAR", 1)
    copias.hacer(b, "una")
    de_verdad = copias.lista
    monkeypatch.setattr(copias, "lista", lambda b_: de_verdad(b_) + [{"id": "20200101-000000-000000", "cuando": "2020-01-01T00:00:00", "motivo": "la borró otra"}])
    assert copias.hacer(b, "otra")
    monkeypatch.setattr(copias, "lista", de_verdad)
    assert [c["motivo"] for c in copias.lista(b)] == ["otra"]
