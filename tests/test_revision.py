"""Lo que hay que mirar en cada cliente (tablero, puerta y agente) y la lista del cierre del año, con la memoria propuesta por el agente."""
import json
import shutil
from datetime import date

import pytest

from facturas.bandeja import Bandeja
from facturas.despacho import Despacho
from facturas.ejemplo import crear as ejemplo
from facturas.mcp import Servidor
from facturas.portal import Portal
from facturas.revision import alertas, urgencia


@pytest.fixture(scope="module")
def molde(tmp_path_factory):
    m = tmp_path_factory.mktemp("molde")
    ejemplo(m)
    return m


@pytest.fixture
def d(tmp_path, molde):
    d = Despacho(tmp_path / "conf" / "despacho.json")
    for k in ("uno", "dos"):
        shutil.copytree(molde, tmp_path / k)
        d.alta(f"bar-{k}", tmp_path / k)
    return d


def _llamar(s, nombre, **args):
    r = s.atender({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": nombre, "arguments": args}})["result"]
    return r["isError"], json.loads(r["content"][0]["text"]) if not r["isError"] else r["content"][0]["text"]


def test_alertas_de_un_cliente(d):
    b = d.bandeja("bar-uno")
    # a diez días del plazo del 1T, con avisos de «Antes de presentar»: urgente, y lo primero
    a = alertas(b, hoy=date(2026, 4, 10))
    assert a[0]["gravedad"] == "urgente" and "vence en 10 días" in a[0]["texto"] and a[0]["donde"] == "/trimestre#2026/1"
    assert [x["gravedad"] for x in a] == sorted((x["gravedad"] for x in a), key=["urgente", "revisa", "para_saber"].index)
    # lejos del plazo, no es urgente
    assert not any(x["gravedad"] == "urgente" for x in alertas(b, hoy=date(2026, 2, 1)))
    # una petición del portal sin contestar desde hace más de dos semanas
    Portal(b).pedir("La escritura del local", "persona")
    hoy = date.today()
    assert not any("sin contestar" in x["texto"] for x in alertas(b, hoy=hoy))
    assert any(x["gravedad"] == "revisa" and "sin contestar" in x["texto"] for x in alertas(b, hoy=date.fromordinal(hoy.toordinal() + 20)))


def test_tablero_puerta_y_agente_por_urgencia(d, tmp_path):
    from facturas.lanzador import Lanzador

    filas = d.tablero(hoy=date(2026, 2, 1))
    assert all("alertas" in f for f in filas)
    filas = d.tablero(hoy=date(2026, 4, 10))
    assert [f["clave"] for f in sorted(filas, key=urgencia)] == ["bar-dos", "bar-uno"]  # los dos urgentes: por clave
    assert urgencia({"clave": "x", "error": "roto"}) < urgencia(filas[0])  # uno que no se puede abrir, lo primero
    error, r = _llamar(Servidor(d), "revision_cartera", fecha="2026-04-10")
    assert not error and [c["cliente"] for c in r["clientes"]] == ["bar-dos", "bar-uno"]
    assert all(a["gravedad"] != "para_saber" for c in r["clientes"] for a in c["alertas"])
    _, todas = _llamar(Servidor(d), "revision_cartera", fecha="2026-04-10", todas=True)
    assert sum(len(c["alertas"]) for c in todas["clientes"]) > sum(len(c["alertas"]) for c in r["clientes"])
    v = Lanzador(d.fichero).revision()
    assert {c["clave"] for c in v["clientes"]} == {"bar-uno", "bar-dos"} and all("alertas" in c for c in v["clientes"])


def test_cierre_y_memoria_propuesta(tmp_path):
    """La lista del cierre de una sociedad, y una propuesta del agente para un apartado de la memoria: no cambia nada hasta que una persona
    la acepta; si el apartado cambia entretanto, caduca."""
    import sys

    from facturas.cierre import lista
    from facturas.propuestas import NoSePuede, Propuestas
    from medicion.casos import CASOS, _modulo

    sys.path.insert(0, str(CASOS))
    carpeta = tmp_path / "sl"
    _modulo("sociedad_reservas").crear(carpeta)
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("sl", carpeta)
    puntos = {x["que"]: x for x in lista(Bandeja(carpeta), 2026)}
    assert puntos["La contabilidad cuadra con los modelos"]["estado"] == "bien"
    assert puntos["Memoria sin huecos"]["estado"] == "falta" and "12. Operaciones con partes vinculadas" in puntos["Memoria sin huecos"]["detalle"]
    s = Servidor(d)
    error, r = _llamar(s, "cierre_anual", cliente="sl", año=2026)
    assert not error and r["faltan"] == sum(x["estado"] == "falta" for x in puntos.values())
    texto = "La sociedad no ha realizado operaciones con partes vinculadas en el ejercicio. El administrador no percibe retribución."
    error, r = _llamar(s, "proponer_memoria", cliente="sl", año=2026, apartado="12. Operaciones con partes vinculadas", texto=texto,
                       motivo="No hay facturas ni movimientos con los socios.")
    assert not error and r["estado"] == "pendiente"
    b = Bandeja(carpeta)
    assert not b.hoja(2026).get("memoria_final")  # nada cambia hasta que una persona acepta
    error, msg = _llamar(s, "proponer_memoria", cliente="sl", año=2026, apartado="99. No existe", texto=texto, motivo="x")
    assert error and "Los apartados son" in msg
    Propuestas(b).aceptar(r["id"], por="ana")
    memoria = dict(map(tuple, b.hoja(2026)["memoria_final"]))
    assert memoria["12. Operaciones con partes vinculadas"] == texto and len(memoria) == 13
    # al lado se guarda el borrador con que se escribió cada apartado: si después cambian las cuentas, se sabe qué cifras son viejas
    from facturas.cuentas_anuales import preparar as cuentas

    assert b.hoja(2026).get("memoria_borrador") == [list(x) for x in cuentas(b, 2026)["memoria"]]
    # una segunda propuesta sobre otro apartado caduca si una persona lo cambia antes
    _, r2 = _llamar(s, "proponer_memoria", cliente="sl", año=2026, apartado="13. Otra información",
                    texto="Número medio de personas empleadas: 0. Período medio de pago a proveedores: 30 días.", motivo="Sin nóminas en el año.")
    hoja = b.hoja(2026)
    hoja["memoria_final"] = [[t, x + " (revisado)" if t == "13. Otra información" else x] for t, x in hoja["memoria_final"]]
    b.guardar_hoja(2026, hoja | {"version": hoja["version"] + 1})
    with pytest.raises(NoSePuede, match="caducada"):
        Propuestas(b).aceptar(r2["id"], por="ana")


def test_los_parametros_del_agente_los_acepta_la_api(d):
    """La API de los modelos rechaza los nombres de parámetro con letras como la ñ, y el agente se queda sin esas herramientas (lo vio la
    prueba con un agente de verdad: sin `contabilidad`, `cierre_anual` ni `proponer_memoria`). El esquema dice «anio»; por dentro es «año»."""
    import re

    from facturas.mcp import HERRAMIENTAS

    assert all(re.fullmatch(r"[a-zA-Z0-9_.-]{1,64}", k) for h in HERRAMIENTAS for k in h["inputSchema"].get("properties", {}))
    assert all(re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", h["name"]) for h in HERRAMIENTAS)
    s = Servidor(d)
    error, r = _llamar(s, "cierre_anual", cliente="bar-uno", anio=2026)
    assert not error and r["año"] == 2026
    assert not _llamar(s, "borrador_trimestre", cliente="bar-uno", anio=2026, trimestre=1)[0]
    assert not _llamar(s, "cierre_anual", cliente="bar-uno", año=2026)[0]  # tal cual, también


def test_trimestre_vencido_sin_presentar(d):
    from facturas.cuentas import presentar

    b = d.bandeja("bar-uno")
    a = alertas(b, hoy=date(2026, 5, 4))
    assert any(x["gravedad"] == "urgente" and "1T de 2026 venció el 20/04/2026" in x["texto"] for x in a)
    presentar(b, 2026, 1)
    assert not any("venció" in x["texto"] for x in alertas(b, hoy=date(2026, 5, 4)))


def _textos(b, hoy):
    from facturas.revision import juntos, vencidos

    return [v["texto"] for v in juntos(vencidos(b, hoy)) if v.get("entero")]


def test_un_trimestre_vencido_sin_nada_apuntado(tmp_path):
    """Con el año anterior presentado, el 1T sin papeles salía entre los plazos hasta su último día y al siguiente desaparecía: «Nada: todo está al día». Quien sigue de alta
    presenta igual, y en módulos paga lo mismo."""
    from facturas import para_decidir, pasos
    from facturas.cuentas import guardar, presentar
    from test_limites import apunta

    b = Bandeja(tmp_path)
    apunta(b, 2026, "ingresos", 11, base="1000", tipo="21")
    presentar(b, 2026, 4)
    assert not _textos(b, date(2027, 4, 20))
    texto, = _textos(b, date(2027, 4, 21))
    assert texto.startswith("El 1T de 2027 venció el 20/04/2027 y no consta como presentado: si ya se presentó, márcalo")
    assert texto.endswith("No hay nada apuntado de esos meses: si el negocio sigue abierto, hay que presentar igual; si cerró, di qué día en «Datos del año».")
    cosa, = [c for c in para_decidir.ver(b, date(2027, 4, 21))["cosas"] if c.get("vencido") and c["t"]]
    assert "De esos meses no hay nada apuntado: si el negocio ya había cerrado, di qué día" in cosa["explica"]
    assert any(p["tipo"] == "vencido" and "ya había cerrado" in p["detalle"] for p in pasos.ver(b, date(2027, 4, 21))["pasos"])
    # con algo apuntado, como siempre; y de varios se dice de cuáles no hay nada
    apunta(b, 2027, "ingresos", 5, base="1000", tipo="21")
    texto, = _textos(b, date(2027, 7, 21))
    assert texto.startswith("El 1T y el 2T de 2027 vencieron (el último, el 20/07/2027)") and " En el 1T de 2027 no hay nada apuntado: si el negocio sigue abierto" in texto
    presentar(b, 2027, 2)
    # el negocio que cerró deja de tener nada que presentar desde el trimestre siguiente, también el año que viene
    h = b.hoja(2027)
    guardar(b, 2027, 2, h["version"], {"ingresos": h["ingresos"]["2"], "otros": [], "tratos": {}, "datos": h["datos"] | {"cese": "15/06/2027"}})
    assert not _textos(b, date(2027, 10, 21)) and not _textos(b, date(2028, 10, 21)) and b.hoja(2028)["datos"]["cese"] == "15/06/2027"
    from facturas.resumen import ver

    assert not [p for p in ver(b, hoy=date(2027, 9, 1))["plazos"] if p["t"]]
    apunta(b, 2027, "ingresos", 8, base="50", tipo="21")  # y si después hay algo, sí
    assert _textos(b, date(2027, 10, 21))[0].startswith("El 3T de 2027 venció")


def test_el_303_de_un_mes_vencido_sin_nada_apuntado(tmp_path):
    """Con el SII es igual, cada mes: sin apuntar nada de enero, su 303 vencía sin que nada lo dijera hasta abril."""
    from facturas.cuentas import guardar, presentar
    from facturas.revision import vencidos
    from test_limites import apunta

    b = Bandeja(tmp_path)
    apunta(b, 2026, "ingresos", 11, base="1000", tipo="21")
    presentar(b, 2026, 4)
    h = b.hoja(2027)
    guardar(b, 2027, 1, h["version"], {"ingresos": [], "otros": [], "tratos": {}, "datos": h["datos"] | {"sii": "1", "sii_motivo": "obligado"}})

    def meses(hoy):
        return [v["texto"] for v in vencidos(b, hoy) if "303 de" in v["texto"]]
    assert meses(date(2027, 3, 1)) == []
    texto, = meses(date(2027, 3, 2))
    assert texto.startswith("El 303 de enero de 2027 venció el 01/03/2027") and texto.endswith("hay que presentarlo cuanto antes. No hay nada apuntado de ese mes: si el negocio sigue abierto, "
                                                                                               "hay que presentar igual; si cerró, di qué día en «Datos del año».")
    h = b.hoja(2027)
    guardar(b, 2027, 1, h["version"], {"ingresos": [], "otros": [], "tratos": {}, "datos": h["datos"] | {"cese": "20/01/2027"}})
    assert len(meses(date(2027, 4, 2))) == 1 and "El 303 de enero" in meses(date(2027, 4, 2))[0]  # de febrero ya no


def test_los_303_de_cada_mes_siguen_vencidos_aunque_del_trimestre_no_quede_nada(tmp_path):
    """Una sociedad en la devolución mensual, sin retenciones: al vencer el trimestre, que no lleva nada más, dejaban de salir los 303 de sus meses, y nadie decía que faltaban."""
    from facturas.cuentas import guardar, presentar_mes
    from facturas.revision import vencidos
    from test_limites import apunta

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Inventos SL", "nif": "B00000018"}
    for mes in (1, 2, 3, 7):
        apunta(b, 2026, "ingresos", mes, base="1000", tipo="21")
    h = b.hoja(2026)
    guardar(b, 2026, 1, h["version"], {"ingresos": h["ingresos"]["1"], "otros": [], "tratos": {}, "datos": h["datos"] | {"forma": "sociedad", "sii": "1", "sii_motivo": "redeme"}})

    def meses(hoy):
        return [v["texto"].partition(" venci")[0].partition(" vencieron")[0] for v in vencidos(b, hoy) if "303 de" in v["texto"]]
    assert meses(date(2026, 4, 10)) == ["Los 303 de enero y febrero de 2026"]
    assert meses(date(2026, 5, 5)) == ["Los 303 de enero, febrero y marzo de 2026"]
    presentar_mes(b, 2026, "05")
    assert meses(date(2026, 11, 5)) == ["El 303 de junio de 2026", "Los 303 de julio, agosto y septiembre de 2026"]


def test_una_carpeta_recien_empezada_no_tiene_nada_vencido(tmp_path):
    """De antes del primer trimestre con algo no se sabe nada: puede que no hubiera negocio."""
    from test_limites import apunta

    b = Bandeja(tmp_path)
    assert not _textos(b, date(2026, 12, 24))
    apunta(b, 2026, "ingresos", 8, base="1000", tipo="21")
    assert _textos(b, date(2026, 12, 24)) == ["El 3T de 2026 venció el 20/10/2026 y no consta como presentado: si ya se presentó, márcalo; si no, hay que presentarlo cuanto antes (con recargo)."]
    # una factura suelta del año pasado (lo que se compró para abrir, o una fecha mal leída) no dice que ya hubiera negocio, y de los trimestres vacíos de en medio no se sabe nada
    from test_rectificar import entra

    entra(b, "A-1", "2025-11-20", 1000)
    dicho, = _textos(b, date(2026, 12, 24))
    assert dicho.startswith("El 4T de 2025 y el 3T de 2026 vencieron") and "nada apuntado" not in dicho
    # con varias, aunque nadie haya escrito ninguna venta, sí
    entra(b, "A-2", "2025-11-21", 100)
    entra(b, "A-3", "2025-12-02", 100)
    dicho, = _textos(b, date(2026, 12, 24))
    assert dicho.startswith("El 4T de 2025, el 1T, el 2T y el 3T de 2026 vencieron") and " no hay nada apuntado: si el negocio sigue abierto, hay que presentar igual" in dicho, dicho


def test_en_modulos_el_cese_es_el_dia_de_baja(tmp_path):
    """El trimestre que empieza con el negocio cerrado no se pide; el 4.º de ese año sí, que lleva la liquidación del IVA."""
    from medicion.casos import _modulo

    from facturas.cuentas import presentar

    _modulo("modulos_bar").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    presentar(b, 2026, 4)
    h = b.hoja(2027)
    b.guardar_hoja(2027, h | {"version": 1, "modulos": h["modulos"] | {"enero": b.hoja(2026)["modulos"]["enero"], "baja": "2027-05-15"}})
    presentar(b, 2027, 1)
    assert [t[:14] for t in _textos(b, date(2027, 12, 31))] == ["El 2T de 2027 "]
    presentar(b, 2027, 2)
    texto, = _textos(b, date(2028, 2, 10))
    assert not _textos(b, date(2027, 12, 31)) and texto.startswith("El 4T de 2027 venció") and texto.endswith("ya había cerrado, pero este 303 hay que presentarlo: lleva el IVA de todo el año.")
    from facturas.resumen import que_toca

    assert que_toca(b, 2027, 4)["modelos"] == ["303"]  # de un trimestre sin actividad no hay pago a cuenta
    assert b.hoja(2028)["datos"]["cese"] == "2027-05-15"


def test_antes_de_marcar_se_dice_que_mas_se_marca(tmp_path):
    """Con el 4.º se marcaban los otros tres sin decirlo, y se iba su aviso de vencidos."""
    from facturas.cuentas import antes_de_marcar
    from test_limites import apunta
    from test_repaso_datos import Pantalla

    b = Bandeja(tmp_path)
    for mes in (2, 5, 8, 11):
        apunta(b, 2026, "ingresos", mes, base="1000", tipo="21")
    assert antes_de_marcar(b, 2026, 1) is None
    p = Pantalla(b)
    try:
        codigo, r = p.pedir("POST", "/api/trimestre/presentado", {"año": 2026, "t": 3})
        assert codigo == 200 and r["pregunta"]["textos"] == [
            "El 1T y el 2T de 2026 no constan como presentados y se marcarán también, con lo que sale ahora para ellos. Si alguno no se ha presentado, déjalo como está: dejaría de avisarse de "
            "que venció."]
        assert [(x["texto"], x["dicho"].split(". ")[0]) for x in r["pregunta"]["opciones"]] == [("Marcarlos todos", "Marcados el 1T, el 2T y el 3T de 2026")] and not b.cierres
        codigo, r = p.pedir("POST", "/api/trimestre/presentado", {"año": 2026, "t": 3, "seguro": True})
        assert codigo == 200 and r["presentados"] == [1, 2, 3]
        codigo, r = p.pedir("POST", "/api/trimestre/presentado", {"año": 2026, "t": 4})
        assert r["pregunta"]["antes"] == [] and "¿Se ha presentado también?" in r["pregunta"]["textos"][0] and 4 not in b.cierres[2026]
        codigo, r = p.pedir("POST", "/api/trimestre/presentado", {"año": 2026, "t": 4, "seguro": True, "con_390": True})
        assert codigo == 200 and r["presentados"] == [1, 2, 3, 4] and list(b.otros_presentados[2026]) == ["390"]
        # sin nada que decir, a la primera
        codigo, r = p.pedir("POST", "/api/trimestre/deshacer", {"año": 2026, "t": 4})
        assert codigo == 200 and r["presentados"] == [1, 2, 3]
    finally:
        p.s.shutdown()
        p.s.server_close()


def test_varios_trimestres_vencidos_en_una_linea(tmp_path):
    """Quien empieza con el año a medias los tiene todos sin marcar. En la puerta, el tablero, el agente, «Para decidir» y los pasos salen juntos, y con
    otra salida: que los presentara otro programa. `resumen.ver` los da uno a uno, y la página los junta con un enlace a cada uno."""
    from facturas.resumen import ver

    from test_limites import apunta

    b = Bandeja(tmp_path)
    for año, mes in ((2025, 11), (2026, 2), (2026, 5), (2026, 8)):
        apunta(b, año, "ingresos", mes, base="100", tipo="21")
    hoy = date(2026, 12, 23)
    vencidos = [x for x in alertas(b, hoy=hoy) if "vencieron" in x["texto"] or "venció" in x["texto"] and "T de" in x["texto"]]
    assert vencidos[0] == {"gravedad": "urgente", "donde": "/trimestre#2025/4", "texto": "El 4T de 2025, el 1T, el 2T y el 3T de 2026 vencieron (el último, el 20/10/2026) y no "
                           "constan como presentados: si ya se presentaron, márcalos; si no, hay que presentarlos cuanto antes (con recargo)."}
    assert len(vencidos) == 1 and sum("no consta como presentado" in v["texto"] and v["t"] is not None for v in ver(b, hoy=hoy)["vencidos"]) >= 4 and ver(b, hoy=hoy)["venir"]

    from facturas import pasos, para_decidir
    from facturas.presentados import de_texto, marcar
    from test_presentados import J303

    def cosa():
        (c,) = [c for c in para_decidir.ver(b, hoy=hoy)["cosas"] if c["tipo"] == "plazo" and c.get("varios")]
        return c
    assert cosa()["varios"] == [(2025, 4), (2026, 1), (2026, 2), (2026, 3)] and cosa()["enlace_texto"] == "Verlos y marcarlos"
    assert cosa()["otro"] == {"enlace": "/venir", "texto": "Los presentó otro programa o la gestoría"}
    paso = pasos.ver(b, hoy=hoy)
    (p,) = [x for x in paso["pasos"] if x.get("otro")]
    assert paso["venir"] and "de octubre de 2025 a septiembre de 2026" in p["titulo"] and "trae los justificantes" in p["detalle"] and p["otro"]["texto"] == "Traer los justificantes"
    # traído uno, los demás siguen pudiendo ser del otro programa; presentado uno con este, ya no
    b.negocio = {"nombre": "Bar", "nif": "00000001R"}
    marcar(b, [de_texto(J303.format(t=1, r="21,00"))])
    assert cosa()["varios"] == [(2025, 4), (2026, 2), (2026, 3)] and cosa()["otro"] and not ver(b, hoy=hoy)["venir"]
    b.cierres = b.cierres | {2026: b.cierres[2026] | {2: {"facturas": [], "303": {}, "130": {}}}}
    assert cosa()["varios"] == [(2025, 4), (2026, 3)] and cosa()["otro"] is None


def test_en_febrero_lo_vencido_va_antes_que_el_trimestre_que_empieza(tmp_path):
    """Con 2026 sin marcar, lo primero que se leía en febrero era que el trimestre que acababa de empezar no tenía ingresos."""
    from facturas import pasos, para_decidir
    from test_limites import apunta

    b = Bandeja(tmp_path)
    for mes in (2, 5, 8, 11):
        apunta(b, 2026, "ingresos", mes, base="1000", tipo="21", nombre="Cliente Inventado SL", nif="B12345674")
        apunta(b, 2026, "ingresos", mes, base="4000", tipo="21", nombre="Cliente Inventado SL", nif="B12345674")
    hoy = date(2027, 2, 10)
    cosas = para_decidir.ver(b, hoy=hoy)["cosas"]
    vencidas = [bool(c.get("vencido")) for c in cosas]
    assert vencidas[0] and vencidas == sorted(vencidas, reverse=True)
    empieza = next(c for c in cosas if c["titulo"] == "No hay ningún ingreso apuntado en este trimestre.")
    assert empieza["gravedad"] == "revisa"  # con el trimestre a medias no impide nada; acabado, sí
    assert next(c for c in para_decidir.ver(b, hoy=date(2027, 4, 2))["cosas"] if c["titulo"] == "No hay ningún ingreso apuntado en este trimestre.")["gravedad"] == "antes"
    p = pasos.ver(b, hoy=hoy)
    assert [x["tipo"] for x in p["pasos"]][:2] == ["vencido", "aviso"] and p["pasos"][0]["titulo"] == "Presenta lo de enero a diciembre de 2026"
    # lo que se presenta antes es el 347, con el que no se paga nada
    assert p["proximo"]["dicho"] == ("No se paga nada. Es lo que hay que contarle a Hacienda del año 2026: clientes y proveedores de más de 3.005,06 € (347).")
    dicho = pasos.ver(b, hoy=date(2027, 4, 10))["proximo"]["dicho"]
    assert dicho == "Son los impuestos de enero a marzo de 2027: IVA del trimestre (303) e IRPF a cuenta (130)."


def test_el_recargo_y_lo_que_se_paga_solo_si_sale_a_pagar(tmp_path):
    """Al vencer un trimestre a compensar ponía «(con recargo)», que es de lo que sale a pagar; y el tablero sumaba el 390, con el que no se paga nada."""
    from facturas.resumen import ver
    from test_limites import apunta

    b = Bandeja(tmp_path)
    apunta(b, 2026, "ingresos", 11, base="1000", tipo="21")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"epigrafe": "673.2"}})

    def vencido():
        (v,) = [v for v in ver(b, hoy=date(2027, 2, 5))["vencidos"] if v["t"] == 4]
        return v["texto"].rsplit("; ", 1)[1]
    assert vencido() == "si no, hay que presentarlo cuanto antes (con recargo)."
    dichos = [a["texto"] for a in alertas(b, hoy=date(2027, 1, 27)) if "vence en" in a["texto"]]
    assert dichos == ["303/130 del 4T vence en 5 días: 390,00 € a pagar.", "390 de 2026 vence en 5 días."]  # 210 del IVA y 180 de la renta, sin los 210 que suma el 390
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"pendiente": "500", "beneficio_anterior": "0"}, "otros": {"4": [
        {"fecha": "2026-11-30", "concepto": "G45", "nombre": "Cuota", "importe": "1000", "nif": "", "retencion": ""}]}})
    assert vencido() == "si no, hay que presentarlo cuanto antes."


def test_los_pagos_de_una_sociedad_por_su_nombre(tmp_path):
    """En el impreso son 1P, 2P y 3P: en una frase, el 1.er, el 2.º y el 3.er pago."""
    from facturas.resumen import ver
    from facturas.sociedades import nombre_202
    from medicion.casos import _modulo

    _modulo("sociedad").crear(tmp_path / "c")
    b = Bandeja(tmp_path / "c")
    from facturas import para_decidir
    cosas = para_decidir.ver(b, hoy=date(2027, 1, 5))["cosas"]
    assert any(c.get("llano") == "Presenta lo del año 2026: 2.º pago a cuenta del Impuesto sobre Sociedades (202)" for c in cosas)
    assert any(c["titulo"].startswith("202 (1.er pago) de 2027: hasta el 20/04/2027") for c in para_decidir.ver(b, hoy=date(2027, 2, 10))["cosas"])
    textos = [v["texto"] for v in ver(b, hoy=date(2027, 1, 5))["vencidos"]]
    assert any(t.startswith("El 202 (2.º pago) de 2026 venció el 20/10/2026 y no consta como presentado") for t in textos), textos
    assert [nombre_202(p) for p in ("1P", "2P", "3P")] == ["1.er pago", "2.º pago", "3.er pago"]


def test_lo_emitido_sin_mandar_solo_impide_su_trimestre(tmp_path):
    """Un tique hecho en enero y sin mandar a la AEAT impedía presentar el 4.º del año anterior (y salía en todos, también en los ya presentados), y dos emitidos y anulados eran «4 facturas»."""
    from facturas import niveles, para_decidir, pasos
    from facturas.cuentas import preparar, presentar
    from facturas.emitir import Emision
    from facturas.resumen import ver
    from test_limites import apunta

    b, hoy, tique = Bandeja(tmp_path), date(2027, 1, 12), {"tipo": "F2", "lineas": [{"concepto": "Menú", "precio": "12", "tipo": "10"}]}
    b.negocio = {"nombre": "Bar Inventado", "nif": "00000001R"}
    for mes in (8, 11):
        apunta(b, 2026, "ingresos", mes, base="1000", tipo="10", numero=f"Z-{mes}")
    presentar(b, 2026, 3)
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}

    def dicen(año, t):
        return [(g, x) for g, x in preparar(b, año, t)["avisos"] if "sin enviar a la AEAT" in x]

    def en_espera():
        cosas = [c for c in para_decidir.ver(b, hoy)["cosas"] if "sin enviar a la AEAT" in c["titulo"]]
        p = pasos.ver(b, hoy)
        return [(c["gravedad"], c["llano"], c["enlace"]) for c in cosas], p["proximo"]["impiden"] - sin_mandar, [x["titulo"] for x in p["pasos"] if x["enlace"] == "/emitir"]
    sin_mandar = pasos.ver(b, hoy)["proximo"]["impiden"]  # lo que ya faltaba: el epígrafe
    e.emitir(tique, hoy)
    un = "Hay un registro de facturas emitidas sin enviar a la AEAT: con VERI*FACTU se envían en cuanto se emiten."
    assert dicen(2027, 1) == [("antes", un)] and dicen(2026, 4) == [("ojo", un + " No es de este trimestre: no impide presentarlo.")]
    assert dicen(2026, 3) == []  # ya presentado, ni para saberlo
    manda = "Manda a Hacienda la factura que has hecho: está sin enviar"
    assert en_espera() == ([("revisa", manda, "/emitir")], 0, [manda])  # se sigue diciendo, una vez, con a dónde ir
    # se cuentan facturas: la anulada lleva dos registros
    e.emitir(tique, hoy)
    e.anular("T2027-00001"), e.anular("T2027-00002")
    (g, x), = dicen(2027, 1)
    assert g == "antes" and x.startswith("Hay 4 registros de facturas emitidas sin enviar a la AEAT, de 2 facturas: ") and niveles.aviso(x).startswith("Hay 2 facturas que has hecho")
    assert niveles.aviso(dicen(2026, 4)[0][1]).endswith("con el certificado. No son de este trimestre: no impiden presentarlo.")
    assert [c["dicho"] for c in ver(b, hoy)["pendiente"]] == ["4 registros de facturas emitidas sin enviar a la AEAT, de 2 facturas"]
    assert en_espera()[0] == [("revisa", "Manda a Hacienda las 2 facturas que has hecho: están sin enviar", "/emitir")]


def test_lo_emitido_en_el_trimestre_que_se_presenta_si_lo_impide(tmp_path):
    from facturas.cuentas import preparar
    from facturas.emitir import Emision

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar Inventado", "nif": "00000001R"}
    e = Emision(b)
    e.ajustes = {"direccion": "Calle Inventada, 1, 00000 Ninguna"}
    linea = {"lineas": [{"concepto": "Menú", "precio": "12", "tipo": "10"}]}
    e.emitir({"tipo": "F2", "fecha_operacion": "2026-12-30", **linea}, date(2027, 1, 2))  # expedida en enero, de una venta de diciembre: cuenta en el 4.º
    assert [g for g, x in preparar(b, 2026, 4)["avisos"] if "sin enviar a la AEAT" in x] == ["antes"]
    assert [g for g, x in preparar(b, 2027, 1)["avisos"] if "sin enviar a la AEAT" in x] == ["ojo"]


def test_en_el_cierre_cada_aviso_acaba_en_su_punto(d, tmp_path):
    """«…no están en las cuentas (1): pinturas.pdf Facturas sin leer en la carpeta (1): luz.pdf.» se leía como una sola frase, y con más de tres no se decía que había otros."""
    from facturas import cuentas
    from facturas.cierre import lista

    (tmp_path / "uno" / "sin leer.pdf").write_bytes(b"%PDF-1.4 nueva")
    b = d.bandeja("bar-uno")
    graves = [x for g, x in cuentas.anual(b, 2026)["graves"] if g == "antes"]
    assert len(graves) > 1 and not graves[0].endswith(".")
    detalle, = [x["detalle"] for x in lista(b, 2026) if x["que"].startswith("Sin avisos de")]
    assert detalle.startswith(f"{graves[0]}. {graves[1][:30]}") and detalle.endswith(f" Y {len(graves) - 3} más." if len(graves) > 3 else ".")


def test_un_negocio_que_ha_cerrado(tmp_path):
    """De después del último día no hay nada que presentar ni que marcar, y no se cuenta en la previsión; lo que falta por marcar del año son los trimestres en que estuvo abierto."""
    from facturas import cierre, cuentas, donde, niveles
    from facturas.rectificar import NoSePuede
    from facturas.resumen import ver
    from facturas.tesoreria import impuestos
    from test_limites import apunta

    b = Bandeja(tmp_path)
    b.negocio = {"nombre": "Bar Inventado", "nif": "00000001R"}
    for mes in (2, 5):
        apunta(b, 2026, "ingresos", mes, base="9000", tipo="10", numero=f"Z-{mes}")
    h = b.hoja(2026)
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"cese": "15/06/2026", "epigrafe": "673.2"}, "version": h["version"] + 1})
    dicho = "En «Datos del año» pone que el negocio cerró el 15/06/2026: el 3T de 2026 es de después, y no hay nada que presentar."
    v = cuentas.ver(b, 2026, 3)
    assert [a["texto"] for a in v["avisos"]] == [dicho] and v["avisos"][0]["llano"] != dicho and v["sin_empezar"] and v["modelos"] == []
    assert cuentas.antes_de_marcar(b, 2026, 3) is None and cuentas.ficheros(b, 2026, 3)[1] == []
    with pytest.raises(NoSePuede, match="cerró el 15/06/2026"):
        cuentas.presentar(b, 2026, 3)
    # la previsión no cuenta «como el del 2T» lo de un trimestre en que ya no había negocio
    assert [x["texto"] for x in impuestos(b, date(2026, 7, 1), date(2027, 2, 28), date(2026, 8, 1))[0]] == ["Modelo 303 del 2T de 2026", "Modelo 130 del 2T de 2026"]

    def quedan():
        return [x for _, x in cuentas.anual(b, 2026)["graves"] if "sin marcar" in x], next(x["estado"] for x in cierre.lista(b, 2026) if x["que"].startswith("Los cuatro trimestres"))
    cuentas.presentar(b, 2026, 1)
    (queda,), estado = quedan()
    assert queda == "Hay un trimestre sin marcar como presentado." and estado != "bien" and donde.de(queda, 2026, 0, cuentas.preparar(b, 2026, 4))["enlace"] == "/trimestre#2026/2"
    cuentas.presentar(b, 2026, 2)
    assert quedan() == ([], "bien") and not [v for v in ver(b, date(2027, 1, 12))["vencidos"]]
    # el resumen del IVA del año sí se presenta: en «Año», que en el 4.º trimestre no sale
    x, = [p for p in ver(b, date(2027, 1, 12))["plazos"] if p["modelos"] == ["390"]]
    assert x["enlace"] == "/anual#2026" and x["aparte"] == {"390": "390"}
    # del año siguiente, ni eso: el resumen del IVA de 2027 salía entre los plazos y el 184 de una comunidad ya cerrada, en rojo
    from medicion.casos import _modulo

    _modulo("comunidad").crear(tmp_path / "cb")
    cb = Bandeja(tmp_path / "cb")
    suya = cb.hoja(2026)
    cb.guardar_hoja(2026, suya | {"datos": suya["datos"] | {"cese": "31/12/2026"}, "version": suya["version"] + 1})
    cuentas.presentar(cb, 2026, 4, con_390=True)
    assert {m for p in ver(cb, date(2027, 1, 12))["plazos"] for m in p["modelos"]} >= {"180", "184"}
    for x in (b, cb):
        assert not ver(x, date(2028, 1, 12))["plazos"] and not ver(x, date(2028, 3, 10))["vencidos"]
    # una comisión del banco no obliga a nada; una venta, sí, y se avisa de que ese día no cuadra
    apunta(b, 2026, "otros", 8, concepto="G20", nombre="Comisión", importe="12")
    assert cuentas.ver(b, 2026, 3)["sin_empezar"] and not _textos(b, date(2026, 10, 21))
    apunta(b, 2026, "ingresos", 8, base="50", tipo="10", numero="Z-8")
    assert _textos(b, date(2026, 10, 21))[0].startswith("El 3T de 2026 venció")
    (aviso,) = [a["texto"] for a in cuentas.ver(b, 2026, 3)["avisos"] if "hay ventas de después" in a["texto"]]
    assert niveles.aviso(aviso) != aviso


def test_en_modulos_lo_de_antes_del_alta_no_es_algo_presentado(tmp_path):
    """Al marcar el 2.º se marcaba también el 1.º, de antes del alta, y su 131 lleva las cuentas del año aunque no pague nada: no es que se presentara algo."""
    from facturas import cuentas, inicio
    from medicion.casos import _modulo

    _modulo("modulos_bar").crear(tmp_path / "c")  # de alta el 1 de abril
    b = Bandeja(tmp_path / "c")
    cuentas.presentar(b, 2026, 2)
    c = b.cierres
    vacio = {"previo": 16029.91, "empleo": 164.39, "amortizacion": 2000.0, "indices": -3882.34, "01": 9484.02, "02": 0.0, "parte": 0.0, "08": 0, "13": 0.0, "15": 0.0, "19": 0.0}
    c[2026] = {1: {"facturas": [], "303": {"46": 0, "71": 0}, "130": vacio, "111": {"28": 0, "30": 0}, "115": {"05": 0}}} | c[2026]  # como lo dejaba la versión anterior
    b.cierres = c
    p = cuentas.preparar(b, 2026, 3)
    assert p["datos"]["primero"] == 2 and sorted(p["hecho"]) == [2] and not [x for _, x in p["avisos"] if "pone que el negocio empezó" in x]
    assert inicio._con_algo({"130": {"01": 100, "parte": 50.0}})
