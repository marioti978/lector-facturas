"""Los perfiles de tests/casos/: cada tipo de cliente, un año entero, contra lo calculado a mano (ver medicion/casos.py)."""
import pytest

from medicion.casos import correr, perfiles


@pytest.mark.parametrize("nombre", perfiles())
def test_perfil(nombre):
    mal, _, bien, _ = correr(nombre)
    assert bien and not mal, "\n".join(f"{c}: se esperaba {e}, sale {s}" for c, e, s, _ in mal)
