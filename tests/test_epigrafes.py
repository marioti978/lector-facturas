"""El epígrafe del IAE, por su número o por lo que hace cada uno (`epigrafes`): la casilla daba por bueno cualquiera, aunque el programa tiene la tabla con los nombres."""
import threading

import pytest

from facturas import epigrafes, niveles
from facturas.bandeja import Bandeja
from facturas.cuentas import guardar, preparar, ver
from facturas.libros import EPIGRAFES, actividad
from facturas.pantalla import servidor
from tests.ventanas import ventanas


@pytest.fixture
def b(tmp_path):
    b = Bandeja(tmp_path / "Negocio")
    b.negocio = {"nombre": "Negocio Inventado", "nif": "00000001R"}
    return b


@pytest.mark.parametrize("dicho,sale", [
    ("peluquería", "972.1"), ("PELUQUERO", "972.1"), ("soy peluquera", "972.1"), ("bar de copas", "673.2"), ("cafetería", "672.1"), ("restaurante", "671.1"), ("panadería", "644.1"),
    ("Frutería", "641"), ("electricista", "504.1"), ("fontanero", "504.2"), ("albañil", "501.3"), ("carpintero", "505.5"), ("taxista", "721.2"), ("camionero", "722"), ("abogada", "731"),
    ("psicóloga", "776"), ("fisioterapeuta", "836"), ("dentista", "834"), ("traductora", "774"), ("programador", "763"), ("diseñador gráfico", "322"), ("fotógrafa", "973.1"),
    ("tienda de ropa", "651.2"), ("tienda online", "665"), ("taller mecánico", "691.2"), ("autoescuela", "933.1"), ("alquiler de viviendas", "861.1"), ("inmobiliaria", "834")])
def test_se_encuentra_por_lo_que_hace(dicho, sale):
    """Entre las primeras, que son las que se ven sin buscar más."""
    assert sale in [x[0] for x in epigrafes.buscar(dicho)[:3]]


def test_se_encuentra_por_su_numero():
    assert epigrafes.buscar("972") == [["972.1", "Servicios de peluquería señoras y caballeros", ""], ["972.2", "Salones e institutos de belleza y gabinetes de estética", ""]]
    assert epigrafes.buscar("972.1") == epigrafes.buscar("9721") == epigrafes.buscar("972")[:1]
    assert epigrafes.buscar("722") == [["722", "Transporte de mercancías por carretera", "A03"], ["722", "Gestores administrativos", "A05"]]  # el mismo número, dos actividades: dice cuál
    assert epigrafes.buscar("zzz") == epigrafes.buscar("") == epigrafes.buscar("999.9") == []
    assert len(epigrafes.buscar("6")) == epigrafes.CUANTAS and {k.split()[0] for k in epigrafes.TAMBIEN} <= set(EPIGRAFES)


@pytest.mark.parametrize("escrito,clase,es,mal", [
    ("972.1", "", "Servicios de peluquería señoras y caballeros", ""), ("9721", "", "Servicios de peluquería señoras y caballeros", ""), ("671.5", "", "Restaurantes: de un tenedor", ""),
    ("722", "", "Transporte de mercancías por carretera, o Gestores administrativos", ""), ("722", "A05", "Gestores administrativos", ""), ("", "", "", ""), (None, "", "", ""),
    ("972", "", "", "le falta la última cifra"), ("999.9", "", "", "no está en la tabla de Hacienda"), ("67", "", "", "no está en la tabla de Hacienda"), ("peluquería", "", "", "aquí va un número")])
def test_dice_que_es_o_que_esta_mal(b, escrito, clase, es, mal):
    dicho, falla = epigrafes.mirar(escrito, clase)
    assert dicho == es and falla.startswith(mal) and bool(falla) == bool(mal)
    guardar(b, 2026, 4, 0, {"ingresos": [], "otros": [], "tratos": {}, "datos": {"epigrafe": escrito or "", "actividad": clase}})
    v = ver(b, 2026, 4)
    assert v["a_que"] == es and [e["texto"] for e in v["errores"] if e["campo"] == "epigrafe"] == [falla] * bool(mal)
    assert not preparar(b, 2026, 4)["errores"]  # se señala en su casilla; de presentar ya avisa quien toca


def test_el_que_no_vale_se_avisa_a_la_vista():
    """Solo lo decía, en jerga, un aviso de los que «Paso a paso» deja plegados."""
    (clase, (g, x)), (_, (g2, y)) = actividad("972"), actividad("9999")
    assert clase == "A03" and g == g2 == "revisa" and "972.1 (Servicios de peluquería" in x and " o 972.2 (Salones" in x and y.startswith("El epígrafe 999.9 no está")
    assert "El 972 puede ser 972.1 (Servicios" in niveles.aviso(x) and "no está en la lista de Hacienda" in niveles.aviso(y)
    assert "671.1 (" in actividad("671")[1][1] and "671.4" not in actividad("671")[1][1]  # de muchos, los primeros
    assert actividad("9999", "A05") == ("A05", None)  # ya se ha dicho de qué clase es


@pytest.fixture
def abierta(b):
    s = servidor(b, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{s.server_port}"
    s.shutdown()
    s.server_close()


def test_en_la_pantalla_se_busca_y_se_elige(b, abierta, tmp_path):
    """Con «peluquería» se quedaba escrito y seguía el aviso de que faltaba el número, sin decir qué estaba mal."""
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/trimestre#2026/4'), i = v.$('datos').querySelector('[name="epigrafe"]'), caja = i.parentElement, lista = () => v.todos('#hallados li').map(x => x.textContent), sale = {};
      const escribe = async x => { i.focus(); i.value = x; await v.document.suceso(i, 'input'); await v.quieta(); }, tecla = key => v.document.suceso(i, 'keydown', { key });
      const guardados = () => v.pedido.filter(x => x[0].endsWith('guardar')).map(x => x[1].datos.epigrafe), clase = v.$('datos').querySelector('[name="actividad"]');
      await escribe('peluquer');
      sale.busca = [lista(), v.$('hallados').hidden, i.getAttribute('aria-expanded'), guardados()];  // y mientras se busca no se guarda
      await tecla('Enter'); await v.quieta();
      sale.elegida = [i.value, caja.querySelector('small').textContent, v.$('hallados').hidden, guardados()];
      await escribe('722');
      await tecla('ArrowDown'); await tecla('Enter'); await v.quieta();
      sale.dos = [i.value, clase.value, caja.querySelector('small').textContent];
      await escribe('peluquería'); await v.document.suceso(i, 'blur'); await v.quieta();  // se va sin elegir: se guarda lo escrito, y se dice
      sale.letras = [v.$('hallados').hidden, guardados().at(-1), caja.querySelector('.nota')?.textContent, i.getAttribute('aria-invalid')];
      await escribe('972.1'); await v.quieta();
      sale.numero = [lista(), caja.querySelector('small').textContent, caja.querySelector('.nota'), guardados().at(-1), clase.value];
      const otra = await ventana(url + '/trimestre#2026/4');
      sale.vuelve = otra.$('datos').querySelector('[name="epigrafe"]').parentElement.querySelector('small').textContent;
      return sale;""", url=abierta)
    es = "Servicios de peluquería señoras y caballeros"
    assert r["busca"] == [["972.1 " + es], False, "true", []] and r["elegida"] == ["972.1", es, True, ["972.1"]]
    assert r["dos"] == ["722", "A05", "Gestores administrativos"]
    assert r["letras"][:2] == [True, "peluquería"] and r["letras"][2].startswith("Aquí va un número") and r["letras"][3] == "true"
    assert r["numero"] == [[], es, None, "972.1", ""] and r["vuelve"] == es  # sin la clase que se había puesto con el 722
    assert b.hoja(2026)["datos"]["epigrafe"] == "972.1"
