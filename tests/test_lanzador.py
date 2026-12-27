"""La puerta del programa: abrir un cliente, empezar uno nuevo, recordar los últimos y pedir quién eres en un despacho con usuarios."""
import http.client
import json
import os
import threading
from pathlib import Path

import pytest

from facturas import demo
from facturas.bandeja import Bandeja
from facturas.lanzador import Lanzador, olvidar, recientes, servidor
from tests.ventanas import ventanas

NIFS = [f"{n:08d}{'TRWAGMYFPDXBNJZSQVHLCKE'[n % 23]}" for n in range(1, 40)]


@pytest.fixture
def lz(tmp_path):
    abiertas = []
    return Lanzador(tmp_path / "conf" / "despacho.json", abrir_pantalla=lambda b, *a: abiertas.append(b.carpeta) or 9000 + len(abiertas)), abiertas


def test_empezar_abrir_y_recordar(lz, tmp_path):
    l, abiertas = lz
    with pytest.raises(ValueError, match="NIF válido"):
        l.abrir(tmp_path / "pelu", "Peluquería", "00000020W", nueva=True)
    assert l.abrir(tmp_path / "pelu", "Peluquería", "00000020C", nueva=True) == "http://127.0.0.1:9001/resumen"
    assert Bandeja(tmp_path / "pelu").negocio == {"nombre": "Peluquería", "nif": "00000020C"}
    assert l.abrir(tmp_path / "pelu") == "http://127.0.0.1:9001/resumen" and len(abiertas) == 1  # la misma pantalla, no otra
    with pytest.raises(ValueError, match="ya se lleva un negocio"):
        l.abrir(tmp_path / "pelu", "Otra", "00000020C", nueva=True)
    with pytest.raises(ValueError, match="no hay datos"):
        l.abrir(tmp_path)
    with pytest.raises(ValueError, match="entera"):
        l.abrir("relativa/carpeta")
    assert [r["nombre"] for r in recientes()] == ["Peluquería"]


def test_en_un_despacho_con_usuarios_hay_que_decir_quien(lz, tmp_path):
    l, _ = lz
    l.abrir(tmp_path / "bar", "Bar", "00000001R", nueva=True)
    l.abrir(tmp_path / "otro", "Otro", "00000004G", nueva=True)
    l.despacho.alta("bar", tmp_path / "bar")
    l.despacho.alta("otro", tmp_path / "otro")
    l.despacho.alta_usuario("eva", "Eva", "titular")
    l.despacho.alta_usuario("luis", "Luis", "consulta", ["otro"])
    l.abiertas.clear()
    with pytest.raises(ValueError, match="quién eres"):
        l.abrir(tmp_path / "bar")
    with pytest.raises(ValueError, match="no lleva"):
        l.abrir(tmp_path / "bar", usuario="luis")
    assert l.abrir(tmp_path / "bar", usuario="eva")
    assert [c["clave"] for c in l.ver()["clientes"]] == ["bar", "otro"] and len(l.ver()["usuarios"]) == 2


def test_solo_desde_este_ordenador_y_esta_pagina(lz):
    l, _ = lz
    s = servidor(l, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("POST", "/api/abrir", json.dumps({"carpeta": "/tmp"}))  # sin la cabecera propia: otra web no puede abrir nada
        assert c.getresponse().status == 403
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("GET", "/api/lanzador", headers={"Host": "otra.web:80"})
        assert c.getresponse().status == 403
        c = http.client.HTTPConnection("127.0.0.1", s.server_port)
        c.request("GET", "/")
        assert c.getresponse().status == 200
    finally:
        s.shutdown()
        s.server_close()


# --- la página, con su guion de verdad (`ventanas`) y un despacho de tres clientes ---


@pytest.fixture
def despacho(tmp_path, monkeypatch):
    """(lanzador, dirección de la puerta, abiertas): «bar» y «abogada» los lleva Luis (contable); «tienda», Marta (solo consulta); Eva es la titular. Lo que hay que mirar en
    cada uno es de mentira, y las pantallas no se abren: `abiertas` dice cuál y de quién."""
    abiertas = []
    l = Lanzador(tmp_path / "conf" / "despacho.json", abrir_pantalla=lambda b, persona, solo_ver, apuntar: abiertas.append((b.carpeta.name, persona, solo_ver)) or 9000 + len(abiertas))
    l.despacho.crear("Asesoría Inventada")
    for nombre, nif in (("Bar", "00000001R"), ("Abogada", "00000003A"), ("Tienda", "00000004G")):
        l.abrir(tmp_path / nombre.lower(), nombre, nif, nueva=True)
    l.despacho.alta_usuario("eva", "Eva", "titular")
    l.despacho.alta_usuario("luis", "Luis", "contable", ["bar", "abogada"])
    l.despacho.alta_usuario("marta", "Marta", "consulta", ["tienda"])
    abiertas.clear()
    l.abiertas.clear()

    def tablero(hoy=None, usuario=None):
        aviso = lambda g, n: {"gravedad": g, "texto": f"{g} {n}", "donde": f"/banco#{n}"}  # noqa: E731
        filas = {"bar": [aviso("revisa", 1)], "abogada": [aviso("urgente", 1), *(aviso("revisa", n) for n in (2, 3, 4)), aviso("para_saber", 5)], "tienda": []}
        return [{"clave": c["clave"], **({"alertas": filas[c["clave"]], "proximo": {"fecha": "2099-02-01", "modelos": ["303", "130"], "t": 4, "año": 2098}} if c["existe"] else {"error": "no está"})}
                for c in l.despacho.clientes(usuario)]

    monkeypatch.setattr(l.despacho, "tablero", tablero)
    monkeypatch.setattr(demo, "raiz", lambda: tmp_path / "Ejemplos")  # nunca en la carpeta de quien pasa las pruebas
    s = servidor(l, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    yield l, f"http://127.0.0.1:{s.server_port}", abiertas
    s.shutdown()
    s.server_close()


def _pide(url, metodo, ruta, cuerpo=None, **cabeceras):
    c = http.client.HTTPConnection("127.0.0.1", int(url.rsplit(":", 1)[1]), timeout=20)
    c.request(metodo, ruta, cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo) if cuerpo is not None else None, {"X-Facturas": "1", **cabeceras})
    r = c.getresponse()
    return r.status, json.loads(r.read())


def test_la_puerta_recuerda_quien_estaba(despacho, tmp_path):
    """El desplegable volvía siempre a la primera de la lista: Marta, que solo consulta, entraba la segunda vez como Eva, la titular, y lo que escribía se guardaba."""
    _, url, abiertas = despacho
    r = ventanas(tmp_path, """
      const v = await ventana(url), sale = {};
      sale.primera = [v.$('usuario').value, v.dice('quien'), v.dice('sec-clientes'), v.dice('sec-recientes'), v.dice('sec-nueva'), v.dice('sec-otra')];
      await v.pon(v.$('usuario'), 'marta');
      sale.orden = v.todos('main > section').map(x => x.id).filter(x => ['sec-clientes', 'sec-otra', 'sec-ejemplos'].includes(x));
      await v.pulsa(v.boton('Tienda'));
      const otra = await ventana(url + '/#marta');  // «← Otros clientes»
      sale.vuelta = [otra.$('usuario').value, otra.mundo.location.hash];
      await otra.pulsa(otra.boton('Tienda'));
      await v.pon(v.$('usuario'), 'luis');
      sale.recargada = (await ventana(url, { pestaña: otra.pestaña })).$('usuario').value;  // cada pestaña, la suya, aunque en otra haya entrado otra persona
      sale.nueva = (await ventana(url)).$('usuario').value;
      return sale;""", url=url)
    assert r["primera"][0] == "" and "Elige quién eres" in r["primera"][1] and r["primera"][2:] == ["", "", "", ""]  # sin decirlo no se abre nada
    assert r["orden"] == ["sec-clientes", "sec-otra", "sec-ejemplos"]  # se ordenaba como el primer día, con los ejemplos delante, y así se quedaba
    assert r["vuelta"] == ["marta", ""] and r["recargada"] == "marta" and r["nueva"] == "luis"
    assert abiertas == [("tienda", "marta", True)]  # las dos veces, ella y solo para mirar (la segunda, la misma pantalla)


def test_nadie_abre_ni_cambia_nada_sin_decir_quien_es_ni_lo_que_no_le_toca(despacho, tmp_path):
    l, url, abiertas = despacho
    pide = lambda ruta, cuerpo: _pide(url, "POST", ruta, cuerpo)  # noqa: E731
    for usuario in ("", "nadie", None):
        assert pide("/api/abrir", {"carpeta": str(tmp_path / "bar"), "usuario": usuario})[0] == 409
        assert pide("/api/abrir", {"carpeta": str(tmp_path / "otro"), "nombre": "Otro", "nif": "00000002W", "nueva": True, "usuario": usuario})[0] == 409
        assert _pide(url, "GET", f"/api/despacho?usuario={usuario or ''}")[0] == 403
        assert _pide(url, "GET", f"/api/revision?usuario={usuario or ''}")[1] == {"clientes": []}
        assert _pide(url, "GET", f"/api/lanzador?usuario={usuario or ''}")[1]["clientes"] == []
    Lanzador(tmp_path / "otro" / "d.json", abrir_pantalla=lambda *a: 1).abrir(tmp_path / "suelta", "Suelta", NIFS[5], nueva=True)  # no es de ningún cliente: tampoco se abre sin decirlo
    assert [pide("/api/abrir", {"carpeta": str(tmp_path / "suelta"), "usuario": u})[0] for u in ("", "nadie", "luis")] == [409, 409, 200] and abiertas.pop() == ("suelta", "luis", False)
    antes = l.despacho.fichero.read_text()
    suyo = {"persona": {"nombre": "Otra", "rol": "titular"}, "persona-baja": {"clave": "eva"}, "baja": {"clave": "bar"}, "marca": {"nombre": "X", "color": ""}, "propia": {"carpeta": str(tmp_path / "bar")}}
    for usuario, cuales in (("luis", suyo), ("marta", suyo | {"alta": {"carpeta": str(tmp_path / "bar")}, "mover": {"clave": "tienda", "carpeta": str(tmp_path / "tienda")}}), ("", suyo | {"alta": {}, "mover": {}})):
        for que, cuerpo in cuales.items():
            assert pide("/api/despacho/" + que, cuerpo | {"usuario": usuario})[0] in (403, 409), (usuario, que)
        assert _pide(url, "POST", "/api/despacho/logo", b"\x89PNG\r\n\x1a\n", **{"X-Usuario": usuario})[0] == 403
        assert _pide(url, "GET", f"/api/despacho?usuario={usuario}")[0] == 403 == _pide(url, "GET", f"/api/despacho/logo?usuario={usuario}")[0]
    assert pide("/api/abrir", {"carpeta": str(tmp_path / "nuevo"), "nombre": "Nuevo", "nif": "00000002W", "nueva": True, "usuario": "marta"})[0] == 403 and not (tmp_path / "nuevo").exists()
    assert pide("/api/despacho/mover", {"clave": "tienda", "carpeta": str(tmp_path / "tienda"), "usuario": "luis"})[0] == 403  # contable, pero no lo lleva
    assert _pide(url, "POST", "/api/despacho/baja", {"clave": "bar", "usuario": "eva"}, **{"X-Facturas": ""})[0] == 403  # otra web abierta en el mismo navegador
    assert l.despacho.fichero.read_text() == antes and not abiertas


def test_cada_persona_ve_sus_clientes_con_lo_urgente_primero(despacho, tmp_path):
    """Al cambiar de persona se quedaban a la vista, y arriba, los clientes de la anterior con sus avisos y sus honorarios; y de cada uno se cortaba a tres sin decirlo."""
    _, url, abiertas = despacho
    r = ventanas(tmp_path, """
      const v = await ventana(url), sale = {}, filas = () => [...v.$('clientes').children].map(li => v.dice(li).replace(li.dataset.carpeta, '|'));
      await v.pon(v.$('usuario'), 'eva');
      sale.eva = filas().length;
      await v.pon(v.$('usuario'), 'luis');
      sale.luis = filas();
      sale.estado = v.dice('revision-estado');
      sale.recientes = v.dice('sec-recientes');
      await v.pulsa(v.boton('y 2 cosas más'));
      sale.todas = filas()[0];
      await v.pulsa(v.boton('Verlo'));
      sale.donde = v.fue;
      await v.pon(v.$('usuario'), 'marta');
      sale.marta = filas();
      sale.nueva = v.dice('sec-nueva');
      return sale;""", url=url)
    plazo = "Próximo plazo: 303 y 130 del 4T de 2098, hasta el 01/02/2099 (quedan"
    assert r["eva"] == 3 and len(r["luis"]) == 2 and "Tienda" not in r["recientes"]
    primera, segunda = r["luis"]
    assert primera.startswith("Abogada") and segunda.startswith("Bar") and plazo in primera and plazo in segunda
    assert "urgente 1" in primera and "revisa 3" in primera and "revisa 4" not in primera and primera.endswith("y 2 cosas más")
    assert r["todas"].endswith("Revisa: revisa 4 VerloPara saber: para_saber 5 Verlo") and "cosas más" not in r["todas"]
    assert r["estado"] == "Un cliente tiene algo urgente: va arriba."
    assert r["donde"] == ["http://127.0.0.1:9001/banco#1"] and abiertas == [("abogada", "luis", False)]
    assert len(r["marta"]) == 1 and plazo in r["marta"][0] and r["nueva"] == ""  # quien solo consulta no empieza clientes


def test_lo_que_se_miraba_para_otra_persona_no_se_le_enseña_a_esta(despacho, tmp_path, monkeypatch):
    """Mirar qué hay que hacer en cada cliente tarda unos segundos: si entretanto se elige a otra persona, la respuesta de la anterior llega después y no es la suya."""
    import time

    l, url, _ = despacho
    rapido = l.despacho.tablero
    monkeypatch.setattr(l.despacho, "tablero", lambda usuario=None: (time.sleep(0.4 if usuario == "luis" else 0), rapido(usuario=usuario))[1])
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/#eva');
      await v.pon(v.$('usuario'), 'luis', { quieta: false });
      await new Promise(x => setTimeout(x, 150));
      await v.pon(v.$('usuario'), 'marta', { quieta: false });
      await new Promise(x => setTimeout(x, 700));
      await v.quieta();
      return [v.dice('revision-estado'), v.$('clientes').children.length];""", url=url)
    assert r == ["Nada urgente en la cartera.", 1]


def test_el_cliente_cuya_carpeta_no_esta_no_desaparece(despacho, tmp_path):
    """Con la carpeta en otro sitio, o en un disco sin conectar, el cliente desaparecía de la puerta sin una palabra, y con él sus plazos."""
    l, url, _ = despacho
    n = Bandeja(tmp_path / "bar")
    n.negocio = n.negocio | {"nombre": "Bar Peña"}  # le cambian el nombre en «Inicio»: la puerta lo ve, y es el que dirá cuando no esté
    l.ver("eva")
    (tmp_path / "abogada").rename(tmp_path / "Abogada 2026")
    assert {c["clave"]: c.get("falta", False) for c in l.ver("luis")["clientes"]} == {"abogada": True, "bar": False}
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/#luis'), sale = { fila: v.dice(v.$('clientes').children[0]), roja: v.$('clientes').children[0].className, estado: v.dice('revision-estado') };
      await v.pulsa(v.boton('Buscarla'));
      sale.abre = v.dice(v.uno('#elegir-carpeta .ruta'));
      await v.pulsa(v.boton('Abogada 2026', v.$('elegir-carpeta')));
      await v.pulsa(v.boton('Es esta', v.$('elegir-carpeta')));
      sale.luego = v.dice(v.$('clientes').children[0]);
      return sale;""", url=url)
    assert r["roja"] == "falta" and r["fila"].startswith("Abogada: no se encuentra su carpeta. Se esperaba en ") and str(tmp_path / "abogada") in r["fila"]
    assert r["estado"] == "De un cliente no se encuentra la carpeta. Nada urgente en los demás." and r["abre"] == str(tmp_path)
    assert r["luego"].startswith("Abogada" + str(tmp_path / "Abogada 2026"))
    # la de otro cliente, la de otro negocio o una sin datos, no; y sin ninguna, siguen saliendo todos
    for mala, dice in ((tmp_path / "tienda", "otro cliente"), (tmp_path, "no hay datos")):
        codigo, x = _pide(url, "POST", "/api/despacho/mover", {"clave": "bar", "carpeta": str(mala), "usuario": "luis"})
        assert codigo == 409 and dice in x["error"]
    Lanzador(tmp_path / "otro" / "d.json", abrir_pantalla=lambda *a: 1).abrir(tmp_path / "suelto", "Otro negocio", "00000002W", nueva=True)
    assert "00000002W" in _pide(url, "POST", "/api/despacho/mover", {"clave": "bar", "carpeta": str(tmp_path / "suelto"), "usuario": "luis"})[1]["error"]
    for c in ("bar", "Abogada 2026", "tienda"):
        (tmp_path / c).rename(tmp_path / f"{c} (disco quitado)")
    assert [(c["nombre"], c["falta"]) for c in l.ver("eva")["clientes"]] == [("Abogada", True), ("Bar Peña", True), ("Tienda", True)]


def test_la_carpeta_suelta_que_no_esta_tampoco_desaparece(tmp_path):
    """Lo mismo sin despacho: quien lleva un solo negocio en un disco sin conectar veía la puerta como el primer día, y al abrir otro dejaba de salir para siempre."""
    l = Lanzador(tmp_path / "conf" / "despacho.json", abrir_pantalla=lambda *a: 9001)
    s = servidor(l, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        for n, nombre in enumerate(("Bar", "Taller", "Kiosco")):
            l.abrir(tmp_path / nombre.lower(), nombre, NIFS[n], nueva=True)
        (tmp_path / "bar").rename(tmp_path / "Bar 2026")
        (tmp_path / "kiosco").rename(tmp_path / "kiosco (disco quitado)")
        l.abrir(tmp_path / "taller")  # abrir otra no la borra de la lista
        r = ventanas(tmp_path, """
          const v = await ventana(url), sale = { filas: v.$('recientes').children.map(x => [x.className, v.dice(x)]) }, bar = v.$('recientes').children[2];
          await v.pulsa(v.boton('Buscarla', bar));
          await v.pulsa(v.boton('Bar 2026', v.$('elegir-carpeta')));
          await v.pulsa(v.boton('Es esta', v.$('elegir-carpeta')));
          sale.fue = v.fue.length;
          const otra = await ventana(url);
          sale.luego = otra.$('recientes').children.map(x => otra.dice(x));
          await otra.pulsa(otra.boton('Quitarla de esta lista'));
          sale.quitada = otra.$('recientes').children.map(x => otra.dice(x));
          return sale;""", url=f"http://127.0.0.1:{s.server_port}")
        de = lambda x: str(tmp_path / x)  # noqa: E731
        assert r["filas"][0] == ["", "Taller" + de("taller")] and [x[0] for x in r["filas"][1:]] == ["falta", "falta"]
        assert r["filas"][1][1].startswith(f"Kiosco: no se encuentra su carpeta. Se esperaba en {de('kiosco')}.") and r["filas"][2][1].startswith("Bar: no se encuentra") and r["fue"] == 1
        assert r["luego"][:2] == ["Bar" + de("Bar 2026"), "Taller" + de("taller")] and r["luego"][2].startswith("Kiosco: no se encuentra") and len(r["luego"]) == 3  # la de antes de «Bar» ya no sale
        assert r["quitada"] == r["luego"][:2] and len(recientes()) == 2
        # lo que sí está no se quita así, y una que vuelve a estar (se conecta su disco) sale como siempre
        assert _pide(f"http://127.0.0.1:{s.server_port}", "POST", "/api/despacho/olvidar", {"carpeta": de("taller")})[0] == 200 and len(recientes()) == 2
        (tmp_path / "taller").rename(tmp_path / "t")
        assert [x.get("falta", False) for x in recientes()] == [False, True]
        (tmp_path / "t").rename(tmp_path / "taller")
        assert [x.get("falta", False) for x in recientes()] == [False, False]
    finally:
        s.shutdown()
        s.server_close()


def test_en_el_despacho_la_que_falta_sale_una_vez(despacho, tmp_path):
    """El cliente cuya carpeta no está ya sale en rojo en su lista: no otra vez en «Abiertos hace poco», ni después de decir dónde está. La del despacho se busca como tal."""
    l, url, _ = despacho
    l.abrir(tmp_path / "eva", "Asesoría Eva", "00000002W", nueva=True, usuario="eva", propia=True)
    l.cambiar_despacho("propia", {"carpeta": str(tmp_path / "eva")}, "eva")
    falta = lambda quien: [(x["nombre"], x.get("propia", False)) for x in l.ver(quien)["recientes"] if x.get("falta")]  # noqa: E731
    (tmp_path / "bar").rename(tmp_path / "bar2")
    (tmp_path / "eva").rename(tmp_path / "eva2")
    assert falta("eva") == [("Asesoría Eva", True)] and falta("luis") == falta("marta") == []
    l.cambiar_despacho("mover", {"clave": "bar", "carpeta": str(tmp_path / "bar2")}, "luis")
    assert falta("luis") == []
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/#eva'), suya = v.todos('#recientes .falta');
      const sale = [suya.length, Boolean(v.boton('Quitarla', suya[0]))];
      await v.pulsa(v.boton('Buscarla', suya[0]));
      await v.pulsa(v.boton('eva2', v.$('elegir-carpeta')));
      await v.pulsa(v.boton('Es esta', v.$('elegir-carpeta')));
      return [...sale, v.todos('#recientes .falta').length, v.avisos.at(-1)];""", url=url)
    assert r == [1, False, 0, "Hecho: ya está otra vez."] and l.ver_despacho("eva")["propia"] == str(tmp_path / "eva2")


def test_el_que_se_empieza_con_despacho_es_un_cliente_mas(despacho, tmp_path):
    """Se quedaba en «Abiertos hace poco»: sin avisos, sin portal ni honorarios, y nada lo decía. Y se podía empezar otra vez a quien ya era cliente."""
    l, url, _ = despacho
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/#luis'), f = v.$('abrir-nueva'), sale = {};
      sale.quienes = v.dice('lleva');
      await v.pon(f.nombre, 'Peña e Hijos, SL');
      await v.pon(f.nif, 'B12345674');
      await v.pon(f.carpeta, donde + '/pena');
      await v.pulsa(v.uno('#lleva input[value=marta]'));
      await v.pulsa(v.boton('Empezar', f));
      sale.fue = v.fue.length;
      const otra = await ventana(url), g = otra.$('abrir-nueva');
      await otra.pon(g.nombre, 'Otra Peña');
      await otra.pon(g.nif, 'B-12345674');
      await otra.pon(g.carpeta, donde + '/pena2');
      await otra.pulsa(otra.boton('Empezar', g));
      sale.aviso = [otra.dice('mismo-nif'), otra.fue.length];
      await otra.pulsa(otra.boton('Empezarlo de todos modos'));
      sale.luego = otra.fue.length;
      return sale;""", url=url, donde=str(tmp_path))
    assert r["quienes"] == "¿Quién lo lleva? Luis Marta (solo consulta)" and r["fue"] == 1
    assert "«Peña e Hijos, SL»" in r["aviso"][0] and r["aviso"][1] == 0 and r["luego"] == 1
    assert {k: c["nif"] for k, c in l.despacho._leer()["clientes"].items() if "pena" in k} == {"pena-e-hijos-sl": "B12345674", "otra-pena": "B12345674"}
    u = l.despacho.usuarios()
    assert "pena-e-hijos-sl" in u["luis"]["clientes"] and "pena-e-hijos-sl" in u["marta"]["clientes"] and "otra-pena" not in u["marta"]["clientes"] and u["eva"]["clientes"] == []
    assert "no lo llevas tú" in _pide(url, "POST", "/api/abrir", {"carpeta": str(tmp_path / "bar2"), "nombre": "Tienda", "nif": "00000004G", "nueva": True, "usuario": "luis"})[1]["error"]


def test_a_quien_lleva_a_otros_se_le_ofrece_crear_su_despacho(tmp_path, monkeypatch):
    """Quien contestaba que lleva las cuentas de otros se quedaba sin despacho (hacía falta el terminal), y con catorce clientes la puerta enseñaba doce sin decirlo."""
    l = Lanzador(tmp_path / "conf" / "despacho.json", abrir_pantalla=lambda *a: 9001)
    monkeypatch.setattr(l.despacho, "tablero", lambda **k: [{"clave": c["clave"], "alertas": []} for c in l.despacho.clientes()])
    s = servidor(l, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{s.server_port}"
    try:
        solo = ventanas(tmp_path, """
          const v = await ventana(url), sale = [v.dice('sec-crear'), v.dice('quien')];
          await v.pulsa(v.boton('Seguir'));
          return [...sale, v.dice('sec-crear'), v.dice('nueva-titulo')];""", url=url)
        assert solo == ["", "", "", "Empezar con tu negocio"]  # quien solo lleva lo suyo no ve nada de esto
        (Path(os.environ["FACTURAS_MAQUINA"]) / "nivel.json").unlink()
        for n in range(14):
            l.abrir(tmp_path / f"c{n:02d}", f"Cliente {n:02d}", NIFS[n], nueva=True)
        r = ventanas(tmp_path, """
          const v = await ventana(url), sale = {};
          await v.pulsa(v.todos('input[name=otros]')[1]);
          await v.pulsa(v.todos('input[name=experiencia]')[2]);
          await v.pulsa(v.boton('Seguir'));
          sale.ofrece = v.dice('sec-crear');
          sale.doce = [v.$('recientes').children.length, v.dice('mas-recientes')];
          await v.pulsa(v.boton('Ver los 14'));
          sale.todos = v.$('recientes').children.length;
          await v.pon(v.$('crear-despacho').nombre, 'Asesoría Inventada');
          await v.pulsa(v.boton('Crearlo'));
          sale.fue = v.fue;
          const p = await ventana(url);
          await p.pulsa(p.boton('Añadir a los clientes del despacho'));
          sale.uno = [p.avisos.at(-1), p.$('clientes').children.length];
          await p.pulsa(p.boton('Añadir los 13 a los clientes del despacho'));
          return { ...sale, todos_dentro: [p.avisos.at(-1), p.$('clientes').children.length, p.dice('mas-recientes'), p.dice('quien')] };""", url=url)
    finally:
        s.shutdown()
        s.server_close()
    assert "Crear un despacho" in r["ofrece"] and r["doce"] == [12, "Ver los 14"] and r["todos"] == 14
    assert r["fue"] == [url + "/despacho"] and r["uno"] == ["«Cliente 13» ya es un cliente del despacho.", 1]
    assert r["todos_dentro"] == ["Añadidos 13 clientes al despacho.", 14, "Ver los 14", ""] and len(l.despacho.clientes()) == 14
    assert l.despacho.marca()["nombre"] == "Asesoría Inventada" and not l.despacho.usuarios()


def test_la_pagina_del_despacho(despacho, tmp_path):
    """Las personas, la marca y la carpeta del despacho solo se podían poner en un terminal."""
    l, url, _ = despacho
    r = ventanas(tmp_path, """
      const sale = {}, luis = await ventana(url + '/despacho#luis', { galleta: {} });
      sale.luis = luis.dice('sec-despacho');
      const v = await ventana(url + '/despacho#eva'), persona = n => v.todos('#sec-despacho li').find(x => x.textContent.startsWith(n));
      sale.solo = v.document.body.classList.contains('en-despacho');  // lo demás de la puerta lo esconde la hoja de estilos
      sale.personas = v.todos('#sec-despacho ul')[0].children.map(v.dice);
      await v.pulsa(v.boton('Añadir a otra persona'));
      await v.pon(v.uno('.ficha-persona input'), 'Carmen Peña');
      await v.pulsa(v.uno('.ficha-persona input[value=bar]'));
      await v.pulsa(v.boton('Guardar', v.uno('.ficha-persona')));
      sale.carmen = [v.dice(persona('Carmen')), v.avisos.at(-1)];
      await v.pulsa(v.boton('Cambiar', persona('Carmen')));
      await v.pon(v.uno('.ficha-persona select'), 'consulta');
      await v.pulsa(v.uno('.ficha-persona input[value=bar]'));
      await v.pulsa(v.boton('Guardar', v.uno('.ficha-persona')));
      sale.sin = v.dice(persona('Carmen'));
      await v.seguido(async () => {
        await v.pulsa(v.boton('Quitar', persona('Carmen')));
        sale.pregunta = v.dice(v.uno('.confirmar'));
        await v.pulsa(v.boton('Quitar a Carmen'));  // el doble clic, que cae en el botón que acaba de salir
      });
      sale.doble = Boolean(persona('Carmen'));
      await new Promise(x => setTimeout(x, 80));
      await v.pulsa(v.boton('Quitar a Carmen'));
      sale.quitada = [Boolean(persona('Carmen')), v.avisos.at(-1)];
      await v.pulsa(v.boton('Quitar', persona('Bar')));
      sale.cliente = v.dice(v.uno('.confirmar'));
      await v.pulsa(v.boton('Dejarlo como está'));
      sale.dejado = [Boolean(v.uno('.confirmar')), Boolean(persona('Bar'))];
      await v.pulsa(v.boton('Quitar', persona('Eva')));
      sale.eva = v.dice(v.uno('.confirmar'));
      await new Promise(x => setTimeout(x, 80));
      await v.pulsa(v.boton('Quitar a Eva'));
      sale.ultima = v.avisos.at(-1);
      const marca = v.todos('#sec-despacho form')[0];
      await v.pon(marca.querySelector('input[name=nombre]'), 'Asesoría Eva');
      await v.pulsa(marca.querySelector('input[type=checkbox]'));
      await v.pon(marca.querySelector('input[name=color]'), '#ffee00');
      await v.pulsa(v.boton('Guardar', marca));
      sale.marca = v.avisos.at(-1);
      const suya = v.todos('#sec-despacho form')[1];
      await v.pon(suya.querySelector('input[name=nif]'), 'B00000018');
      v.eval(`raiz = ${JSON.stringify(donde)}`);
      await v.pulsa(v.boton('Empezarla', suya));
      sale.propia = [v.avisos.at(-1), v.dice(v.todos('#sec-despacho p').at(-1))];
      return sale;""", url=url, donde=str(tmp_path))
    assert r["luis"].endswith("Esto solo lo puede ver y cambiar un titular del despacho.") and r["solo"]
    assert r["personas"][0].startswith("Eva (tú)Titular: todos los clientes, y el despacho") and "Contable: lleva Abogada y Bar" in r["personas"][1]
    assert "Contable: lleva Bar" in r["carmen"][0] and r["carmen"][1] == "Carmen Peña ya está en el despacho." and "Consulta: todavía no lleva ningún cliente" in r["sin"]
    assert "deja de ver y de guardar desde ahora mismo" in r["pregunta"] and r["doble"] and r["quitada"] == [False, "Carmen Peña ya no está en el despacho."]
    assert "Su carpeta no se toca" in r["cliente"] and str(tmp_path / "bar") in r["cliente"] and r["dejado"] == [False, True]
    assert "Eres tú" in r["eva"] and "último titular" in r["ultima"]
    m = l.despacho.marca()
    assert m["nombre"] == "Asesoría Eva" and "no se leería bien" in r["marca"] and m["color"] not in ("", "#ffee00")
    assert r["propia"][0].startswith("Hecho.") and "Asesoría Eva" in r["propia"][1] and l.despacho._leer()["honorarios"]["propia"] == str(tmp_path / "Asesoría Eva")
    assert len(l.despacho.clientes()) == 3  # la carpeta del despacho no es la de un cliente más
    hecho = [json.loads(x) for x in l.despacho.registro.read_text().splitlines()]
    assert [x["accion"] for x in hecho if x["quien"] == "persona:eva"] == ["usuario-alta", "usuario-cambia", "usuario-baja", "marca", "carpeta-propia"]


def test_la_ficha_de_una_persona_que_ha_cambiado_otro_titular(despacho, tmp_path):
    """Va entera, con los clientes que lleva: guardar un nombre con la página de antes le devolvía el cliente, o el papel, que otro titular le acababa de quitar."""
    l, url, _ = despacho
    l.despacho.alta_usuario("ana", "Ana", "titular")
    r = ventanas(tmp_path, """
      const eva = await ventana(url + '/despacho#eva', { galleta: {} }), ana = await ventana(url + '/despacho#ana', { galleta: {} }), sale = {};
      const luis = v => v.todos('#sec-despacho li').find(x => x.textContent.startsWith('Luis')), abre = v => v.pulsa(v.boton('Cambiar', luis(v))), ficha = (v, s) => v.uno(`.ficha-persona ${s}`);
      await abre(eva);
      await abre(ana); await ana.pulsa(ficha(ana, 'input[value=bar]')); await ana.pulsa(ana.boton('Guardar', ana.uno('.ficha-persona')));
      sale.ana = [ana.avisos.at(-1), ana.dice(luis(ana))];
      await eva.pon(ficha(eva, 'input'), 'Luis Pérez'); await eva.pulsa(eva.boton('Guardar', eva.uno('.ficha-persona')));
      sale.eva = [eva.avisos.at(-1), eva.dice(luis(eva))];
      await abre(eva); await eva.pon(ficha(eva, 'input'), 'Luis Pérez'); await eva.pulsa(eva.boton('Guardar', eva.uno('.ficha-persona')));
      sale.bien = eva.avisos.at(-1);
      return sale;""", url=url)
    assert r["ana"][0] == "Guardado." and "lleva Abogada" in r["ana"][1] and "Bar" not in r["ana"][1]
    assert r["eva"][0].startswith("La ficha de Luis se ha cambiado en otra ventana") and "lleva Abogada" in r["eva"][1] and r["bien"] == "Guardado."
    assert l.despacho.usuarios()["luis"] == {"nombre": "Luis Pérez", "rol": "contable", "clientes": ["abogada"]}


def test_la_primera_persona_es_quien_la_pone(tmp_path):
    l = Lanzador(tmp_path / "conf" / "despacho.json", abrir_pantalla=lambda *a: 9001)
    l.despacho.crear("Asesoría")
    l.abrir(tmp_path / "bar", "Bar", "00000001R", nueva=True)
    s = servidor(l, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path, """
          const v = await ventana(url + '/despacho'), sale = [v.dice('quien')];
          await v.pulsa(v.boton('Añadir a la primera persona'));
          sale.push(v.uno('.ficha-persona select').options.map(o => o.value), v.dice(v.uno('.ficha-persona')).includes('La primera es titular'));
          await v.pon(v.uno('.ficha-persona input'), 'Eva Ruiz');
          await v.pulsa(v.boton('Guardar', v.uno('.ficha-persona')));
          sale.push(v.$('usuario').value, v.avisos.at(-1));
          await v.pulsa(v.boton('Quitar', v.todos('#sec-despacho li')[0]));
          sale.push(v.dice(v.uno('.confirmar')));
          await new Promise(x => setTimeout(x, 80));
          await v.pulsa(v.boton('Quitar a Eva'));
          return [...sale, v.dice('quien'), v.dice('sec-despacho').includes('Añadir a la primera persona')];""", url=f"http://127.0.0.1:{s.server_port}")
    finally:
        s.shutdown()
        s.server_close()
    assert r[:4] == ["", ["titular"], True, "eva-ruiz"] and "eres tú" in r[4] and "lo ve y lo cambia todo" in r[5] and r[6:] == ["", True] and not l.despacho.usuarios()


def test_la_primera_persona_lo_ve_como_dijo_en_la_puerta(tmp_path):
    """Quien contestaba las dos preguntas de la puerta, creaba su despacho y se ponía la primera las veía otra vez en la primera pantalla."""
    from facturas import niveles

    niveles.guardar("completo")
    l = Lanzador(tmp_path / "conf" / "despacho.json")
    l.despacho.crear("Asesoría")
    eva = l.cambiar_despacho("persona", {"nombre": "Eva Ruiz", "rol": "titular"})["clave"]
    luis = l.cambiar_despacho("persona", {"nombre": "Luis", "rol": "contable"}, eva)["clave"]
    assert [niveles.elegido(x, l.despacho.fichero) for x in (eva, luis)] == ["completo", None]  # a los demás se les pregunta: es de cada uno


def test_quien_vuelve_al_despacho_recupera_su_clave(despacho, tmp_path):
    """Con su clave van su cuota y sus facturas: dándolo otra vez de alta desde la puerta salía con otra, y volvía sin ellas."""
    l, _, _ = despacho
    d = l.despacho._leer()
    l.despacho._escribir(d | {"honorarios": {"clientes": {"bar": {"importe": "100", "desde": "2026-01"}}}})
    l.cambiar_despacho("baja", {"clave": "bar"}, "eva")
    otro = Lanzador(tmp_path / "otro" / "d.json", abrir_pantalla=lambda *a: 1)
    otro.abrir(tmp_path / "otro-bar", "Bar", "00000002W", nueva=True)
    assert l.cambiar_despacho("alta", {"carpeta": str(tmp_path / "otro-bar"), "lleva": []}, "eva") == {"clave": "bar-2"}  # otro que se llama igual, no
    assert l.cambiar_despacho("alta", {"carpeta": str(tmp_path / "bar"), "lleva": ["luis"]}, "eva") == {"clave": "bar"} and "bar" in l.despacho.usuarios()["luis"]["clientes"]


def test_todo_lo_que_piden_las_paginas_existe_y_se_sirve(tmp_path, monkeypatch):
    """La puerta pedía un guion que no estaba en ningún sitio: la petición se quedaba sin contestar y solo se veía en la consola del navegador."""
    import re

    from facturas import fallos, lanzador, pantalla, portal_servidor
    from facturas.despacho import Despacho
    from facturas.pantalla import servidor as de_pantalla
    from facturas.portal import Portal

    web, faltan, vistas = pantalla.WEB, [], set()
    b = Bandeja(tmp_path / "bar")
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar", b.carpeta)
    enlace = "/p/" + Portal(b).enlace_nuevo("http://127.0.0.1:8350").rsplit("/", 1)[1]
    sirven = [(servidor(Lanzador(d.fichero), 0), [r for r, (_, f) in lanzador.ESTATICOS.items() if f == "text/html"]), (de_pantalla(b, 0), [r for r, (_, f) in pantalla.ESTATICOS.items() if f == "text/html"]),
              (portal_servidor.servidor(d, 0), [enlace])]
    for s, _ in sirven:
        threading.Thread(target=s.serve_forever, daemon=True).start()

    def trae(s, ruta):
        c = http.client.HTTPConnection("127.0.0.1", s.server_port, timeout=20)
        c.request("GET", ruta)
        r = c.getresponse()
        return r.status, r.getheader("Content-Type"), r.read()

    try:
        for s, paginas in sirven:
            for pagina in paginas:
                codigo, tipo, html = trae(s, pagina)
                assert (codigo, tipo) == (200, "text/html; charset=utf-8"), pagina
                for ruta in re.findall(r'<(?:script|link|img|source)\b[^>]*?\b(?:src|href)="(/[^"#?]*)', html.decode()):
                    vistas.add(ruta)
                    if trae(s, ruta)[0] != 200:
                        faltan.append((pagina, ruta))
        assert not faltan and {"/despacho.js", "/comun.js", "/portal-cifrado.js", "/estilo.css", "/icono.svg"} <= vistas
        # y lo que hay en la carpeta, lo sirve alguien: un guion que nadie pide sobra
        servidos = {n for x in (lanzador.ESTATICOS, pantalla.ESTATICOS, portal_servidor.ESTATICOS) for n, _ in x.values()} | {"portal-cliente.html"}
        assert {f.name for f in web.iterdir() if f.suffix in (".js", ".css", ".html", ".svg")} == {n for n in servidos if not n.startswith("ayuda/")}
        # y si un día falta uno, se contesta y queda apuntado
        for modulo, s in ((lanzador, sirven[0][0]), (pantalla, sirven[1][0]), (portal_servidor, sirven[2][0])):
            monkeypatch.setitem(modulo.ESTATICOS, "/no-esta.js", ("no-esta.js", "text/javascript"))
            codigo, _, dice = trae(s, "/no-esta.js")
            assert codigo == 500 and json.loads(dice)["error"], modulo.__name__
        assert [x["error"] for x in fallos.leer()] == ["FileNotFoundError"] * 3
    finally:
        for s, _ in sirven:
            s.shutdown()
            s.server_close()


def test_el_doble_clic_no_confirma_en_la_puerta(despacho, tmp_path):
    """«Empezarlo de cero» borra lo que se haya tocado en un ejemplo y pide otra pulsación: un doble clic la daba, porque el botón no se mueve."""
    _, url, _ = despacho
    r = ventanas(tmp_path, """
      const v = await ventana(url + '/#eva'), sale = [];
      v.eval(`ejemplos([{ clave: 'no-existe', titulo: 'Una cafetería', que: '', hecho: true }])`);
      const b = v.boton('Empezarlo de cero');
      await v.seguido(async () => { await v.pulsa(b, { quieta: false }); await v.pulsa(b, { quieta: false }); });
      sale.push(b.textContent, v.pedido.length);
      await new Promise(x => setTimeout(x, 80));
      await v.pulsa(b, { quieta: false });
      sale.push(v.pedido.map(x => x[0]));
      return sale;""", url=url)
    assert r == ["Sí, borrar lo que he tocado en él", 0, ["/api/ejemplo"]]


def test_con_ctrl_k_se_va_a_otro_cliente(despacho, tmp_path, monkeypatch):
    """Buscar otro cliente desde el que se tiene abierto no lo encontraba: había que volver a la puerta y mirar en la lista."""
    from facturas.pantalla import servidor as de_pantalla

    l, url, abiertas = despacho
    s = de_pantalla(Bandeja(tmp_path / "bar"), 0, persona="luis", despacho=l.despacho.fichero, volver=url + "/#luis", sigue=l.despacho.vigilar(tmp_path / "bar", "luis"))
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path, """
          const v = await ventana(suya + '/resumen');
          v.eval('abrirOrdenes()');
          await v.quieta();
          await v.pon(v.uno('#ordenes input'), 'abogada');
          const salen = v.todos('#ordenes [role="option"]').map(v.dice), grupo = v.dice(v.uno('#ordenes .grupo'));
          await v.pulsa(v.uno('#ordenes [role="option"]'));
          await v.pon(v.uno('#ordenes input'), 'tienda');
          const ajena = v.dice(v.uno('#ordenes .nada')), puerta = await ventana(v.fue[0]);
          return { salen, grupo, ajena, fue: v.fue, puerta: puerta.fue, quien: puerta.$('usuario').value };""", suya=f"http://127.0.0.1:{s.server_port}")
    finally:
        s.shutdown()
        s.server_close()
    assert r["salen"] == ["Abogada"] and r["grupo"] == "Otros clientes" and r["ajena"] == "Nada con eso."  # la que no lleva, no
    assert r["fue"] == [url + "/#luis/abogada"] and r["puerta"] == ["http://127.0.0.1:9001/resumen"] and r["quien"] == "luis" and abiertas == [("abogada", "luis", False)]


def test_desde_un_ejemplo_no_salen_los_clientes_del_despacho(despacho, tmp_path):
    """Un ejemplo se abre sin decir quién es, y con Ctrl + K salían los clientes de todo el despacho, con su NIF, también a quien no lleva ninguno."""
    from facturas.pantalla import _otros_clientes

    l, url, _ = despacho
    b, de = Bandeja(tmp_path / "ejemplo"), l.despacho.fichero
    assert _otros_clientes(b, None, de, url + "/") == [] == _otros_clientes(b, "nadie", de, url + "/")
    assert [x["nombre"] for x in _otros_clientes(b, "luis", de, url + "/#luis")] == ["Abogada", "Bar"]
    solo = Lanzador(tmp_path / "solo" / "d.json", abrir_pantalla=lambda *a: 1).despacho
    solo.crear("Sin personas")
    solo.alta("bar", tmp_path / "bar")
    assert [x["nombre"] for x in _otros_clientes(b, None, solo.fichero, url + "/")] == ["Bar"]  # sin personas, todos, como siempre


def test_la_puerta_de_los_inventados_no_abre_lo_de_verdad(despacho, tmp_path):
    """El despacho inventado tiene su propia puerta, que no sabe quién lleva a los clientes de verdad: por ella se abría cualquiera, sin decir quién es, y se cambiaba sin quedar apuntado."""
    l, _, _ = despacho
    abiertas = []
    otra = Lanzador(tmp_path / "Ejemplos" / "despacho.json", abrir_pantalla=lambda b, *a: abiertas.append(b.carpeta.name) or 1, de_ejemplo=True)
    otra.despacho.crear("Despacho de Ejemplo")
    l.abrir(tmp_path / "bar", usuario="luis")
    suya = str(tmp_path / "bar")
    for hacer in (lambda: otra.abrir(suya), lambda: otra.recuperar(suya), *(lambda que=que: otra.cambiar_despacho(que, {"carpeta": suya, "clave": "bar", "igual": True}) for que in ("alta", "mover", "propia"))):
        with pytest.raises(ValueError, match="negocios inventados"):
            hacer()
    assert abiertas == [] and otra.ver()["recientes"] == [] and otra.despacho.clientes() == []  # ni dice cuáles son
    (tmp_path / "inventado").mkdir()
    otra.abrir(tmp_path / "inventado" / "nuevo", "Nuevo", "00000002W", nueva=True)  # lo que se empieza en ella, sí
    otra.abrir(tmp_path / "inventado" / "nuevo")
    assert abiertas == ["nuevo"]


def test_la_carpeta_de_quien_ya_no_es_cliente_es_de_los_titulares(despacho, tmp_path):
    """Al quitarlo de la lista decía que quien lo lleva deja de verlo, y era al revés: su carpeta pasaba a no ser de nadie, salía entre los abiertos hace poco de todos y la abría y la
    cambiaba cualquiera, sin quedar apuntado. Con la que fue del propio despacho, igual: lleva las facturas de los clientes y, en las remesas, sus cuentas."""
    from facturas.honorarios import Honorarios

    l, url, _ = despacho
    recientes_de = lambda u: [Path(x["carpeta"]).name for x in _pide(url, "GET", f"/api/lanzador?usuario={u}")[1]["recientes"]]  # noqa: E731
    otro = Lanzador(tmp_path / "otro" / "d.json", abrir_pantalla=lambda *a: 1)
    for nombre, nif in (("asesoria", NIFS[10]), ("asesoria nueva", NIFS[10])):
        otro.abrir(tmp_path / nombre, "Asesoría", nif, nueva=True)
    for nombre in ("asesoria", "asesoria nueva"):
        Honorarios(l.despacho).poner_propia(tmp_path / nombre)
    l.abrir(tmp_path / "bar", usuario="luis")
    l.cambiar_despacho("baja", {"clave": "bar"}, "eva")
    assert recientes_de("luis") == ["abogada"] and recientes_de("marta") == ["tienda"] and {"bar", "asesoria", "asesoria nueva"} <= set(recientes_de("eva"))
    for quien in ("luis", "marta"):
        for suya in ("bar", "asesoria"):
            codigo, d = _pide(url, "POST", "/api/abrir", {"carpeta": str(tmp_path / suya), "usuario": quien})
            assert codigo == 409 and "solo la abre un titular" in d["error"], (quien, suya)
    assert _pide(url, "POST", "/api/despacho/alta", {"carpeta": str(tmp_path / "bar"), "lleva": [], "usuario": "luis"})[0] == 403  # ni se la pone él solo
    assert _pide(url, "POST", "/api/abrir", {"carpeta": str(tmp_path / "bar"), "usuario": "eva"})[0] == 200
    l.cambiar_despacho("alta", {"carpeta": str(tmp_path / "bar"), "lleva": ["luis"]}, "eva")
    assert l.abrir(tmp_path / "bar", usuario="luis") and "quitadas" in l.despacho._leer() and str(tmp_path / "bar") not in l.despacho._leer()["quitadas"]
    olvidar(tmp_path / "tienda")
    l.cambiar_despacho("baja", {"clave": "tienda"}, "eva")
    vuelve = next(x for x in _pide(url, "GET", "/api/lanzador?usuario=eva")[1]["recientes"] if x["nombre"] == "Tienda")
    assert vuelve["suelto"] and "tienda" not in str(recientes_de("luis"))  # a mano para volver a ponerla, aunque no se hubiera abierto desde aquí
    import shutil

    shutil.rmtree(tmp_path / "tienda")  # borrada de verdad, en su sitio se puede empezar otra
    assert l.abrir(tmp_path / "tienda", "Otra Tienda", NIFS[20], nueva=True, usuario="luis")


def test_quien_ya_no_esta_sigue_teniendo_su_nombre(despacho):
    """La clave de quien se quitaba la heredaba la siguiente que se llamara igual, con lo que había hecho la otra; y en las facturas que aprobó salía su clave, y no su nombre."""
    from facturas.pantalla import _personas

    l, _, _ = despacho
    d = l.despacho
    assert l.cambiar_despacho("persona", {"nombre": "Ana Ruiz", "rol": "contable"}, "eva") == {"clave": "ana-ruiz"}
    l.cambiar_despacho("persona-baja", {"clave": "ana-ruiz"}, "eva")
    assert "ana-ruiz" not in d.usuarios() and d.nombre("ana-ruiz") == "Ana Ruiz" == _personas(d.fichero)["ana-ruiz"]["nombre"]
    assert l.cambiar_despacho("persona", {"nombre": "Ana Ruiz", "rol": "consulta"}, "eva") == {"clave": "ana-ruiz-2"}
    assert not d.puede("ana-ruiz", "bar", "ver") and _personas(d.fichero)["ana-ruiz-2"]["rol"] == "consulta"


def test_lo_que_llega_raro_a_la_puerta_se_contesta_en_claro(despacho, tmp_path):
    """Contestaba con lo que dice Python («'list' object has no attribute 'get'»), una carpeta que en realidad es un fichero quedaba como un fallo del programa, y un nombre que se queda en
    nada dejaba la carpeta hecha a medias."""
    from facturas import fallos

    _, url, _ = despacho
    (tmp_path / "fichero").write_text("hola")
    nuevo = {"carpeta": str(tmp_path / "nuevo"), "nombre": "Nuevo", "nif": "00000002W", "nueva": True, "usuario": "eva"}
    for ruta in ("/api/abrir", "/api/recuperar", "/api/carpetas", "/api/ejemplo", "/api/despacho/alta", "/api/despacho/persona", "/api/despacho/olvidar"):
        for crudo in (b"", b"[]", b"null", b'"x"', b"{", b"\xff\xfe", b"[" * 90_000):
            assert _pide(url, "POST", ruta, crudo) == (409, {"error": "datos no válidos"}), (ruta, crudo[:9])
    assert _pide(url, "POST", "/api/abrir", nuevo | {"usuario": ["eva"]}) == (409, {"error": "datos no válidos"})
    casos = {"es un fichero": nuevo | {"carpeta": str(tmp_path / "fichero")}, "dentro de un fichero": nuevo | {"carpeta": str(tmp_path / "fichero" / "x")}, "sin nombre": nuevo | {"nombre": "\x00\x07"},
             "entre los datos de otro": nuevo | {"carpeta": str(tmp_path / "bar" / ".facturas" / "nuevo")}, "a medias": nuevo | {"carpeta": "nuevo"}}
    for caso, cuerpo in casos.items():
        codigo, d = _pide(url, "POST", "/api/abrir", cuerpo)
        assert codigo == 409 and d["error"][0].isupper() and d["error"].endswith("."), (caso, d)
    for que in ("alta", "mover", "propia"):
        for suya in ("~nadie", "bar", "\x00"):
            assert "Elige la carpeta" in _pide(url, "POST", "/api/despacho/" + que, {"carpeta": suya, "clave": "bar", "usuario": "eva"})[1]["error"], (que, suya)
    assert not (tmp_path / "nuevo").exists() and not (tmp_path / "bar" / ".facturas" / "nuevo").exists() and fallos.leer() == []


def test_quien_se_es_en_el_ejemplo_no_se_es_en_el_despacho(despacho, tmp_path):
    """El navegador guarda quién entró la última vez, y lo guarda igual para las dos puertas: quien había puesto personas en el despacho inventado y hacía de «Eva» entraba después en el de
    verdad como Eva, la titular, sin haberlo dicho."""
    _, url, _ = despacho
    otra = Lanzador(tmp_path / "Ejemplos" / "despacho.json", abrir_pantalla=lambda *a: 1, de_ejemplo=True)
    otra.despacho.crear("Despacho de Ejemplo")
    otra.despacho.alta_usuario("eva", "Eva", "titular")
    otra.despacho.alta_usuario("ana", "Ana", "titular")
    s = servidor(otra, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    try:
        r = ventanas(tmp_path, """
          const v = await ventana(inventada), sale = {};
          const ana = (await ventana(inventada + '/#ana')).$('usuario').value;
          await v.pon(v.$('usuario'), 'eva');
          sale.ejemplo = [v.$('usuario').value, (await ventana(inventada, { pestaña: v.pestaña })).$('usuario').value, ana];
          sale.de_verdad = (await ventana(url)).$('usuario').value;
          const suya = await ventana(url);
          await suya.pon(suya.$('usuario'), 'luis');
          sale.luis = [(await ventana(url)).$('usuario').value, (await ventana(url + '/#marta')).$('usuario').value, (await ventana(url)).$('usuario').value];
          sale.raro = (await ventana(url + '/#eva;path=/x')).$('usuario').value;
          return sale;""", url=url, inventada=f"http://127.0.0.1:{s.server_port}")
    finally:
        s.shutdown()
        s.server_close()
    assert r["ejemplo"] == ["eva", "eva", "ana"] and r["de_verdad"] == ""
    assert r["luis"] == ["luis", "marta", "marta"] and r["raro"] == "marta"  # y en la de verdad, como siempre


def test_un_cliente_abierto_con_otras_mayusculas_es_el_mismo(despacho, tmp_path, monkeypatch):
    """En un disco de red o en un Mac es la misma carpeta: salían dos pantallas de lo mismo, y la escrita de la otra manera, en «Abiertos hace poco» de quien no lleva a ese cliente."""
    l, son = despacho[0], os.path.samefile
    monkeypatch.setattr(os.path, "samefile", lambda a, b: str(a).casefold() == str(b).casefold() or son(a, b))
    una = l.abrir(str(tmp_path / "bar"), usuario="eva")
    assert l.abrir(str(tmp_path / "BAR"), usuario="eva") == una and [Path(x["carpeta"]).name for x in recientes()] == ["bar", "tienda", "abogada"]
    with pytest.raises(ValueError, match="no lleva"):
        l.abrir(str(tmp_path / "BAR"), usuario="marta")
