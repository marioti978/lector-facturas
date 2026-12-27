import json

import pytest


def _programa_aparte(d, poner):
    (d / "productor.json").write_text(json.dumps({"nombre": "Productor Inventado", "nif": "00000002W"}))
    poner("FACTURAS_PRODUCTOR", str(d / "productor.json"))
    poner("FACTURAS_MAQUINA", str(d))
    poner(
        "FACTURAS_DESPACHO", str(d / "despacho.json")
    )  # sin despacho, salvo que la prueba ponga el suyo
    return d


@pytest.fixture(scope="module", autouse=True)
def programa_del_modulo(tmp_path_factory):
    """Los moldes que se montan una vez por módulo se crean antes que el `programa` de cada prueba. Sin esto usaban el productor y el
    estado de verdad de este ordenador: un molde que emite (el del SII) apuntaba su carpeta temporal en la lista de obligados real, y en
    un ordenador sin `productor.json` no se podía montar."""
    mp = pytest.MonkeyPatch()
    d = _programa_aparte(tmp_path_factory.mktemp("programa-modulo"), mp.setenv)
    yield d
    mp.undo()


@pytest.fixture(autouse=True)
def programa(tmp_path_factory, monkeypatch, programa_del_modulo):
    """Los ficheros del programa y del ordenador (quien lo fabrica, los negocios que emiten) van aparte en cada prueba: nunca los de verdad."""
    return _programa_aparte(tmp_path_factory.mktemp("programa"), monkeypatch.setenv)


@pytest.fixture(autouse=True)
def version_al_dia(monkeypatch):
    """Las pruebas no dependen del día en que se pasan: la versión es de hoy y no caduca. Que la de verdad no haya caducado lo mira una
    sola prueba, `test_version.test_version_vigente`, que dice qué hacer. Las de la caducidad ponen su propia fecha."""
    from datetime import date

    from facturas import version

    monkeypatch.setattr(version, "FECHA", date.today().isoformat())


@pytest.fixture(autouse=True)
def sin_preguntar_la_hora(monkeypatch):
    """Las pruebas no salen a internet: la hora de la AEAT (`verifactu.desfase`, que la pantalla pregunta al abrir «Emitir») «no se puede
    saber», como sin red. Antes, cada prueba que abría esa pantalla llamaba a la página de cotejo de la AEAT. La que prueba el desfase
    pasa el suyo."""
    from facturas import verifactu

    monkeypatch.setattr(verifactu, "desfase", lambda *a, **k: None)


# Cada cambio de permisos es una línea en el registro de auditoría del sistema (auditd vigila los chmod) y las pruebas lo llenaban:
# el programa crea sus ficheros ya con el modo (`facturas.privado`). Esta guarda cuenta los os.chmod y os.fchmod de cada prueba.
import sys

_CHMOD = {"n": 0}
MAX_CHMOD = 5


def _contar(evento, args):
    if evento == "os.chmod":
        _CHMOD["n"] += 1


sys.addaudithook(_contar)


def _copiar_sin_permisos(origen, destino, *a, **k):
    """`shutil.copytree` sin un chmod por fichero y carpeta (los hace copystat): las pruebas copian sus moldes así. Cada fichero se crea ya con su modo."""
    import os
    import shutil
    from pathlib import Path

    origen, destino = Path(origen), Path(destino)
    for raiz, _, ficheros in os.walk(origen):
        d = destino / Path(raiz).relative_to(origen)
        d.mkdir(mode=0o700, parents=True, exist_ok=True)
        for f in ficheros:
            with open(Path(raiz, f), "rb") as de, os.fdopen(os.open(d / f, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, os.stat(Path(raiz, f)).st_mode & 0o777), "wb") as a:
                shutil.copyfileobj(de, a)
    return destino


# El ejemplo tarda siete segundos (hace los PDF, los «escanea» y los lee con el OCR) y lo usan más de treinta pruebas: el primero que se
# crea en cada proceso se guarda, y los demás son copias suyas. Las pruebas lo importan después de esto, así que ya cogen este. La que
# mira cómo se crea (los permisos, sin algún programa instalado) usa el de verdad: `ejemplo.crear.de_verdad`.
import atexit
import shutil
import tempfile
from pathlib import Path

from facturas import ejemplo as _ejemplo

_MOLDE = []


def _crear_ejemplo(carpeta):
    if _MOLDE:
        _copiar_sin_permisos(_MOLDE[0], carpeta)
        return
    limpia = not Path(carpeta).exists() or not any(Path(carpeta).iterdir())
    _crear_ejemplo.de_verdad(carpeta)
    if limpia:  # con algo de la prueba dentro no vale de molde
        _MOLDE.append(Path(tempfile.mkdtemp(prefix="facturas-molde-")))
        atexit.register(shutil.rmtree, _MOLDE[0], ignore_errors=True)
        _copiar_sin_permisos(carpeta, _MOLDE[0])


_crear_ejemplo.de_verdad = _ejemplo.crear
_ejemplo.crear = _crear_ejemplo


@pytest.fixture(autouse=True)
def sin_copiar_permisos(monkeypatch):
    import shutil

    monkeypatch.setattr(shutil, "copytree", _copiar_sin_permisos)


@pytest.fixture(autouse=True)
def pocos_chmod(sin_copiar_permisos):
    _CHMOD["n"] = 0
    yield
    assert _CHMOD["n"] <= MAX_CHMOD, f"{_CHMOD['n']} cambios de permisos en esta prueba: crea los ficheros con su modo (facturas.privado)"
