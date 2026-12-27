"""Cambiar lo que se presenta una vez al año (390, 190, 180, 184 y 347) cuando ya está presentado. Datos inventados."""
from datetime import date

import pytest
from test_rectificar import N303, entra, negocio
from test_rectificar import lista as por_trimestres

from facturas import cuentas, ficheros_aeat, niveles, rectificar, sustitutivas
from facturas.cierre import lista as cierre
from facturas.importes import eur
from facturas.para_decidir import ver as para_decidir
from facturas.pasos import ver as pasos
from facturas.resumen import ver as inicio

DIA, LUEGO = date(2027, 2, 10), date(2027, 3, 15)
GESTORA, LOCAL, OTRO = "00000003A", "00000005M", "B00000026"
FICHA = {"provincia": "28", "inmueble": "1", "catastral": "9872023VH5797S0001WX", "via_tipo": "Calle", "via": "Inventada", "numero": "1", "local_provincia": "28",
         "municipio": "Madrid", "cp": "28001"}
N390, N347 = "3900000000012", "3472026000001"


def completa(b):
    cuentas.guardar_terceros(b, b.terceros["version"], {n: "28" for n in ("B00000018", OTRO, GESTORA, LOCAL)}, b.terceros["declarante"],
                             perceptores={GESTORA: FICHA | {"nombre": "Gestora, Ana"}, LOCAL: FICHA | {"nombre": "Local, Luis"}}, año=2026)


def cambia(b, numero, base, retencion=0, tipo=21):
    """La factura de ese número, con otro importe (de un año presentado, una nueva no cambia nada: va al siguiente)."""
    x = next(x for x in b.todas() if x["datos"]["numero_factura"] == numero)
    cuota = round(base * tipo / 100, 2)
    b.decidir(x["id"], "aprobada", x["datos"] | {"iva": [{"tipo": tipo, "base": base, "cuota": cuota}], "retencion": retencion, "total": round(base + cuota - retencion, 2)})


@pytest.fixture
def b(tmp_path):
    """Un año entero presentado: 6.050,00 € a un proveedor y 605,00 € a otro, una gestora con retención y el alquiler del local."""
    b = negocio(tmp_path / "b", [("2026-02-10", 10000), ("2026-05-10", 8000), ("2026-08-10", 9000), ("2026-11-10", 7000)], [("2026-01-15", 4000), ("2026-12-20", 1000)])
    entra(b, "X-1", "2026-12-21", 500, OTRO, emisor="Otro Inventado SL")
    entra(b, "G-1", "2026-03-31", 1000, GESTORA, retencion=150, emisor="Gestora Inventada")
    entra(b, "L-1", "2026-04-02", 3000, LOCAL, retencion=570, emisor="Local Inventado")
    h, trato = b.hoja(2026), {"iva": "", "gasto": "", "base": ""}
    cuentas.guardar(b, 2026, 1, h["version"], {"ingresos": h["ingresos"]["1"], "otros": [], "datos": h["datos"] | {"epigrafe": "505.5"}, "tratos": {
        "B00000018": trato | {"concepto": "G01"}, OTRO: trato | {"concepto": "G01"}, GESTORA: trato | {"concepto": "G19"}, LOCAL: trato | {"concepto": "G12"}}})
    completa(b)
    cuentas.presentar(b, 2026, 4)
    cuentas.presentar_aparte(b, 2026, ["390", "190", "180", "347"], hoy=DIA)
    return b


def como_antes(b):
    """Lo mismo, en una carpeta de antes: el 390 se daba por presentado con el 4.º trimestre y lo que decía iba en su cierre."""
    marcas, c = b.otros_presentados, b.cierres
    c[2026][4]["390"] = {"declarado": marcas[2026].pop("390")["declarado"]}
    b.otros_presentados, b.cierres = marcas, c


def hay(b):
    return {x["modelo"]: x for x in cuentas.anual(b, 2026)["sustituir"]}


def que_cambia(b, modelo):
    return [(f["hacer"], f["quien"], [(c["que"], c["era"], c["es"]) for c in f["cambios"]]) for f in hay(b)[modelo]["filas"]]


def avisos(b):
    dichos = [(g, x) for g, x in cuentas.anual(b, 2026)["graves"] if "en «Año» (2026), en «Corregir lo presentado»" in x]
    assert all(niveles.aviso(x) != x for _, x in dichos)
    return dichos


def test_recien_presentado_no_hay_nada_que_cambiar(b):
    assert list(hay(b)) == ["390", "190", "180", "347"] and not any(x["filas"] or x["espera"] or x["sin_foto"] for x in hay(b).values()) and avisos(b) == []
    assert [f["importes"] for f in b.otros_presentados[2026]["190"]["declarado"]] == [{"Pagado": 1000, "Retenciones": 150}]
    assert [(f["quien"], f["importes"]) for f in b.otros_presentados[2026]["347"]["declarado"]] == [
        ("Proveedor Inventado SL", {"Total del año": 6050, "1.º trimestre": 4840, "4.º trimestre": 1210})]
    assert b.otros_presentados[2026]["390"]["declarado"]["86"] == 5145 and not sustitutivas.de_estos_años(b, LUEGO)


def test_el_347_que_cambia(b):
    """Una factura del proveedor era de más, y otro que ahora pasa de 3.005,06 €: una línea que cambia y otra que falta."""
    cambia(b, "C-1", 2000)
    cambia(b, "X-1", 3000)
    assert que_cambia(b, "347") == [("cambiar", "Proveedor Inventado SL", [("Total del año", 6050, 7260), ("4.º trimestre", 1210, 2420)]),
                                    ("añadir", "Otro Inventado SL", [("Total del año", 0, 3630), ("4.º trimestre", 0, 3630)])]
    assert "el 347 (cambian 2 líneas)" in avisos(b)[0][1] and avisos(b)[0][0] == "revisa" and hay(b)["347"]["espera"] == ""
    antes = b.otros_presentados
    with pytest.raises(rectificar.NoSePuede, match="Falta decir cómo se presentó"):
        sustitutivas.presentada(b, 2026, "347")
    with pytest.raises(rectificar.NoSePuede, match="13 cifras"):
        sustitutivas.fichero(b, 2026, "347", "347")
    normal = cuentas.fichero_informativa(b, 2026, "347")[0].read_bytes()
    f, mal = sustitutivas.fichero(b, 2026, "347", N347)
    crudo = f.read_bytes()
    assert f.name == "2026_347_sustitutiva.347" and mal == [] and normal[107:135] == b"3472026000001  " + b"0" * 13
    assert crudo[107:135] == b"3472026000002 S3472026000001" and crudo[:107] + crudo[135:] == normal[:107] + normal[135:] and len(crudo) == 1500
    assert sustitutivas.presentada(b, 2026, "347", "fichero", N347, LUEGO)["clase"] == "sustitutiva"
    assert not hay(b)["347"]["filas"] and sustitutivas.numeros(2026, hay(b)["347"]) == ("3472026000002", "3472026000003")
    # la marca no se quita con un cambio apuntado; se deshace, y vuelve lo de antes
    with pytest.raises(rectificar.NoSePuede):
        cuentas.presentar_aparte(b, 2026, ["347"], si=False)
    sustitutivas.deshacer(b, 2026, "347")
    assert b.otros_presentados == antes and hay(b)["347"]["filas"]
    # quien lo presentó en el formulario lo cambia allí: no hay número que dar ni otro fichero
    assert sustitutivas.presentada(b, 2026, "347", "formulario", "", LUEGO)["clase"] == "cambiada"
    assert sustitutivas.numeros(2026, hay(b)["347"]) == ("3472026000001", "3472026000002")
    with pytest.raises(rectificar.NoSePuede):
        sustitutivas.deshacer(b, 2026, "190")


def test_el_390_va_detras_de_los_303(b):
    cambia(b, "C-1", 2000)
    assert hay(b)["390"]["espera"] == "303 del 4.º trimestre de 2026"
    assert ("cambiar", "Resultado de la liquidación", [("", 5145, 4935)]) in que_cambia(b, "390")
    assert ("cambiar", "Compras corrientes al 21 %: cuota", [("", 1995, 2205)]) in que_cambia(b, "390")
    with pytest.raises(rectificar.NoSePuede, match="Corrige antes el 303"):
        sustitutivas.fichero(b, 2026, "390", N390)
    assert any("se cambia en «Año»" in n for n in rectificar.ver(b, 2026, 4, cuentas.preparar(b, 2026, 4), LUEGO)["por"][0]["notas"])
    no_cuadra = lambda: [x for _, x in cuentas.anual(b, 2026)["graves"] if x.startswith("La liquidación del año no cuadra")]  # noqa: E731
    assert no_cuadra() == []  # mientras no se corrija el 303 no puede cuadrar, y ya se dice que hay que corregirlo
    rectificar.presentada(b, 2026, 4, "303", {"justificante": N303, "iban": "", "devuelta": None}, LUEGO)
    assert hay(b)["390"]["espera"] == "" and no_cuadra() == []
    normal, _ = ficheros_aeat.hacer_anual(b, 2026)
    with pytest.raises(rectificar.NoSePuede, match="empieza por 390"):
        sustitutivas.fichero(b, 2026, "390", N303)
    f, mal = sustitutivas.fichero(b, 2026, "390", N390)
    (de, casillas), (a, suyas) = (ficheros_aeat.leer(x, "390", 2026) for x in (normal, f.read_text("iso-8859-15")))
    assert f.name == "2026_0A_390_sustitutiva.txt" and mal == [] and casillas == suyas
    assert {n: x for (_, n), x in a.items() if de.get((_, n)) != x} == {23: "1", 25: N390}
    sustitutivas.presentada(b, 2026, "390", justificante=N390, hoy=LUEGO)
    assert not hay(b)["390"]["filas"] and b.otros_presentados[2026]["390"]["corregido"][0]["justificante"] == N390
    # cambiado, no se le quita la marca; la del trimestre no tiene que ver con la suya
    rectificar.deshacer(b, 2026, 4, "303")
    with pytest.raises(rectificar.NoSePuede, match="El 390 de 2026"):
        cuentas.presentar_aparte(b, 2026, ["390"], si=False)
    cuentas.deshacer_presentado(b, 2026, 4)
    assert "390" in hay(b)
    sustitutivas.deshacer(b, 2026, "390")
    cuentas.presentar_aparte(b, 2026, ["390"], si=False)
    assert "390" not in hay(b)


def test_el_390_en_una_carpeta_de_antes(b):
    """Se marcaba con el 4.º trimestre: sigue constando, se compara y se cambia igual, y se va con la marca del trimestre."""
    como_antes(b)
    assert list(hay(b)) == ["390", "190", "180", "347"] and sustitutivas.con_el_trimestre(b, 2026)
    assert not [x for x in inicio(b, hoy=DIA)["vencidos"] if "390" in x["texto"]]
    del_390 = next(m for m in cuentas.ver(b, 2026, 4)["modelos"] if m["nombre"] == "390")
    assert del_390["con_el_trimestre"] and "clave" not in del_390
    cuentas.presentar_aparte(b, 2026, ["390"])  # ya consta: no se guarda otra marca
    assert "390" not in b.otros_presentados[2026]
    cambia(b, "C-1", 2000)
    assert ("cambiar", "Resultado de la liquidación", [("", 5145, 4935)]) in que_cambia(b, "390")
    pregunta = cuentas.antes_de_quitar(b, 2026, 4)
    assert "el 390 (cambian " in pregunta["textos"][0] and pregunta["corregir"]
    rectificar.presentada(b, 2026, 4, "303", {"justificante": N303, "iban": "", "devuelta": None}, LUEGO)
    antes = b.cierres
    sustitutivas.presentada(b, 2026, "390", justificante=N390, hoy=LUEGO)
    assert not hay(b)["390"]["filas"] and b.cierres[2026][4]["390"]["corregido"][0]["justificante"] == N390
    rectificar.deshacer(b, 2026, 4, "303")
    with pytest.raises(rectificar.NoSePuede, match="El 390 de 2026"):
        cuentas.deshacer_presentado(b, 2026, 4)
    sustitutivas.deshacer(b, 2026, "390")
    assert b.cierres[2026][4]["390"] == antes[2026][4]["390"]
    cuentas.deshacer_presentado(b, 2026, 4)
    assert "390" not in hay(b)


def test_marcar_el_trimestre_no_da_por_presentado_el_390(b):
    """En el 4.º trimestre no salía en ningún sitio, no se hacía su fichero y al marcarlo se daba por presentado: quien presentaba los demás no sabía que le faltaba."""
    cuentas.presentar_aparte(b, 2026, ["390"], si=False)
    cuentas.deshacer_presentado(b, 2026, 4)
    pregunta = cuentas.antes_de_marcar(b, 2026, 4)
    assert pregunta["falta_390"] and not pregunta["antes"] and [(x["texto"], x["con_390"]) for x in pregunta["opciones"]] == [("Sí, también el 390", True), ("El 390, todavía no", False)]
    tarjeta = next(m for m in cuentas.ver(b, 2026, 4)["modelos"] if m["nombre"] == "390")
    assert (tarjeta["resultado"], tarjeta["clave"], tarjeta["hasta"], tarjeta["presentado"]) == (5145, "390", "2027-02-01", "")
    assert "390" not in [m["nombre"] for t in (1, 2, 3) for m in cuentas.ver(b, 2026, t)["modelos"]]
    p, hechos = cuentas.ficheros(b, 2026, 4)
    assert "2026_0A_390.txt" in [f.name for f in hechos] and len(p["problemas_aeat"]) == len(set(p["problemas_aeat"]))
    del_390, = [f for f in cuentas.ver(b, 2026, 4)["preparado"]["ficheros"] if f.get("modelo") == "390"]
    assert del_390["sale"] == "informativo: no se paga nada"
    cuentas.presentar(b, 2026, 4)
    assert "390" not in hay(b) and [v["aparte"] for v in inicio(b, hoy=DIA)["vencidos"]] == [["390"]] and not cuentas.antes_de_marcar(b, 2026, 1)
    for hoy in (date(2027, 6, 10), date(2027, 12, 20)):  # se recuerda todo el año, como el trimestre con el que vence: a los cuatro meses dejaba de decirse
        assert [v["aparte"] for v in inicio(b, hoy=hoy)["vencidos"] if v["año"] == 2026] == [["390"]]
    assert next(m for m in cuentas.ver(b, 2026, 4)["modelos"] if m["nombre"] == "390")["clave"] == "390"  # con el trimestre cerrado, el suyo sigue ahí
    # y sus ficheros son ya para comprobar, pero el del 390 no: se dice mientras no conste
    dice = lambda: [x["texto"] for x in cuentas.ver(b, 2026, 4)["preparado"]["faltan"] if "presentado" in x["texto"]]  # noqa: E731
    cuentas.ficheros(b, 2026, 4)
    assert [x[:25] for x in dice()] == ["El 4T ya está presentado:", "El 390 no consta como pre"] and niveles.aviso(dice()[1]) != dice()[1]
    cuentas.presentar_aparte(b, 2026, ["390"], hoy=DIA)
    assert [x[:9] for x in dice()] == ["El 4T ya "]
    assert "390" in hay(b) and not inicio(b, hoy=DIA)["vencidos"]
    # y los dos de una vez, si se dice
    cuentas.presentar_aparte(b, 2026, ["390"], si=False), cuentas.deshacer_presentado(b, 2026, 4)
    cuentas.presentar(b, 2026, 4, con_390=True)
    assert "390" in hay(b) and b.cierres[2026][4]["390"] is False


def test_el_190_y_el_180_van_detras_de_lo_retenido(b):
    cambia(b, "G-1", 1200, 180)
    cambia(b, "L-1", 4000, 760)
    assert {m: hay(b)[m]["espera"] for m in ("190", "180")} == {"190": "111 del 1.º trimestre de 2026", "180": "115 del 2.º trimestre de 2026"}
    for t, que, n in ((1, "111", "1110000000015"), (2, "115", "1150000000012")):
        rectificar.presentada(b, 2026, t, que, {"justificante": n, "iban": "", "devuelta": None}, LUEGO)
    assert que_cambia(b, "190") == [("cambiar", "Gestora, Ana", [("Pagado", 1000, 1200), ("Retenciones", 150, 180)])]
    assert que_cambia(b, "180") == [("cambiar", "Local, Luis", [("Pagado", 3000, 4000), ("Retenciones", 570, 760)])]
    for m in ("190", "180"):
        f, _ = sustitutivas.fichero(b, 2026, m, f"{m}2026000001")
        assert f.read_bytes()[107:135].decode() == f"{m}2026000002 S{m}2026000001" and f.name == f"2026_{m}_sustitutiva.{m}"
        sustitutivas.presentada(b, 2026, m, "fichero", f"{m}2026000001", LUEGO)
    assert not hay(b)["190"]["filas"] and not hay(b)["180"]["filas"]


def test_lo_que_se_deja_de_declarar(b):
    """El único del 347 se queda en menos de 3.005,06 €: no hay fichero que hacer, se da de baja."""
    cambia(b, "C-0", 400)
    x = hay(b)["347"]
    assert x["nadie"] and que_cambia(b, "347") == [("quitar", "Proveedor Inventado SL", [("Total del año", 6050, 0), ("1.º trimestre", 4840, 0), ("4.º trimestre", 1210, 0)])]
    with pytest.raises(rectificar.NoSePuede, match="no hay a quién declarar"):
        sustitutivas.fichero(b, 2026, "347", N347)
    assert list(sustitutivas.ver([x], 2026)[0]["pasos"]) == ["nadie"]
    assert sustitutivas.presentada(b, 2026, "347", hoy=LUEGO)["clase"] == "baja" and not hay(b)["347"]["filas"]
    assert sustitutivas.ver([hay(b)["347"]], 2026)[0]["hechos"] == [{"dia": "2027-03-15", "como": "dado de baja"}]


def test_cambiarlo_por_segunda_vez(b):
    """El número que hace falta es el del último, no el del que ya se cambió; y el escrito para el fichero no se pierde al recargar."""
    def pide(modelo):
        x, = [x for x in sustitutivas.ver(list(hay(b).values()), 2026) if x["modelo"] == modelo]
        return x["ultimo"], x["preparado"], x["numero"]

    b.otros_presentados = {2026: {"347": b.otros_presentados[2026]["347"]}}
    cambia(b, "C-1", 2000)
    assert pide("347") == ("", {}, N347)
    sustitutivas.fichero(b, 2026, "347", N347)
    assert pide("347") == ("", {"justificante": N347, "via": "fichero"}, N347)
    sustitutivas.presentada(b, 2026, "347", hoy=LUEGO)
    assert pide("347") == ("2027-03-15", {}, "3472026000002") and b.otros_presentados[2026]["347"]["corregido"][0]["justificante"] == N347
    cambia(b, "C-1", 3000)
    for hacer in (lambda: sustitutivas.fichero(b, 2026, "347", N347), lambda: sustitutivas.presentada(b, 2026, "347", "fichero", N347, LUEGO)):
        with pytest.raises(rectificar.NoSePuede, match="ya se cambió por otro"):
            hacer()
    f, _ = sustitutivas.fichero(b, 2026, "347", "3472026000002")
    assert f.read_bytes()[107:135] == b"3472026000003 S3472026000002"


def test_la_renta_presentada_que_luego_cambia(b, monkeypatch):
    """De ella solo quedaba el día: con una factura tardía, «Inicio» cambiaba la cifra sola, seguía poniendo «presentado» y decía que todo estaba al día."""
    from facturas import renta, version

    mayo = date(2027, 5, 10)

    def escribe(**k):
        h = b.hoja(2026)
        b.guardar_hoja(2026, h | {"renta": (h.get("renta") or {}) | k, "version": h["version"] + 1})

    def en_inicio():
        r = inicio(b, hoy=mayo)
        x, = [p for p in r["plazos"] if p["modelos"] == ["100"]]
        return x["importes"], x["presentado"], [c["dicho"] for c in r["pendiente"] if "salen distintas" in c["texto"]]

    escribe(comunidad="madrid")
    cuentas.presentar_aparte(b, 2026, ["100"], hoy=date(2027, 5, 3))
    r, d = renta.calcular(b, 2026), b.otros_presentados[2026]["100"]
    assert d["dia"] == "2027-05-03" and (d["declarado"]["neto"], d["declarado"]["resultado"]) == (["0224", r["d1"]["0224"]], ["0670", r["cuota"]["0670"]])
    assert not hay(b)["100"]["filas"] and en_inicio() == ([("100", r["cuota"]["0670"])], True, [])
    entra(b, "T-1", "2026-12-28", 1000)
    ahora = renta.calcular(b, 2026)
    assert [(f["que"], *f["cambios"][0].values()) for f in hay(b)["100"]["filas"]] == [
        ("casilla 0224", "", r["d1"]["0224"], ahora["d1"]["0224"]), ("casilla 0670", "", r["cuota"]["0670"], ahora["cuota"]["0670"])]
    assert en_inicio() == ([("100", r["cuota"]["0670"])], True, ["1 declaración presentada que ahora sale distinta: renta de 2026"])  # lo que se presentó, y que ya no es eso
    (g, texto), = [x for x in avisos(b) if x[1].startswith("La renta")]
    assert g == "revisa" and "rendimiento neto de la actividad, " in texto and texto.endswith("hay que rectificarla: en «Año» (2026), en «Corregir lo presentado».")
    era = r["cuota"]["0670"]  # «-1.843,63 €» no dice de quién es
    assert f"de aquí, {eur(abs(era))} {'a devolver' if era < 0 else 'a pagar'} al presentarla y " in texto and " -" not in texto
    paso, = [p for p in pasos(b, mayo)["pasos"] if p["tipo"] == "corregir"]
    assert paso["enlace"] == "/anual#2026/corregir" and "sale a pagar" in paso["detalle"]  # con ella sí se paga
    x, = [x for x in cuentas.ver_anual(b, 2026)["sustituir"] if x["modelo"] == "100"]
    assert (x["dicho"], x["cambian"], list(x["pasos"]), x["numero"]) == ("la renta", "cambian el rendimiento neto y el resultado", ["100"], "")
    with pytest.raises(rectificar.NoSePuede, match="no lleva fichero"):
        sustitutivas.fichero(b, 2026, "100")
    assert sustitutivas.presentada(b, 2026, "100", hoy=LUEGO)["clase"] == "rectificada" and not hay(b)["100"]["filas"]
    with pytest.raises(rectificar.NoSePuede, match="La renta de 2026 tiene declaraciones corregidas"):
        cuentas.presentar_aparte(b, 2026, ["100"], si=False)
    sustitutivas.deshacer(b, 2026, "100")
    assert b.otros_presentados[2026]["100"] == d and hay(b)["100"]["filas"]
    # si solo cambia la cuota y el programa es otro, son sus tablas: aquí no se ha tocado nada
    sustitutivas.presentada(b, 2026, "100", hoy=LUEGO)
    escribe(comunidad="cataluna")
    assert [f["que"] for f in hay(b)["100"]["filas"]] == ["casilla 0670"]
    monkeypatch.setattr(version, "VERSION", "99.0")
    assert not hay(b)["100"]["filas"]


def test_quitar_su_marca_con_algo_por_cambiar(b):
    """El 390, el 347 o la renta llevan su propia marca, y quitarla y volver a ponerla borraba lo que había que corregir sin preguntar: el programa daba por presentado lo de ahora."""
    from test_repaso_datos import Pantalla

    from facturas import copias

    decia = b.otros_presentados
    assert cuentas.antes_de_quitar_aparte(b, 2026, ["390", "347"]) is None  # salen como se presentaron: no hay nada que perder
    cambia(b, "C-1", 2000)
    assert cuentas.antes_de_quitar_aparte(b, 2026, ["190"]) is None and cuentas.antes_de_quitar_aparte(b, 2025, ["347"]) is None
    p = Pantalla(b)
    try:
        def quita(claves, **mas):
            return p.pedir("POST", "/api/presentado", {"año": 2026, "claves": claves, "si": False, **mas})

        assert [quita(x)[0] for x in ([{}], [3], ["303"], [])] == [400] * 4  # ni se pregunta por lo que no existe
        codigo, r = quita(["347"])
        texto, = r["pregunta"]["textos"]
        assert codigo == 200 and texto.startswith("Con lo que hay ahora no sale como se presentó el 347 (cambia una línea). Al quitar la marca se pierde lo que se presentó")
        assert r["pregunta"]["corregir"] == "/anual#2026/corregir" and b.otros_presentados == decia
        assert "no salen como se presentaron el 390 (cambian " in quita(["390", "347"])[1]["pregunta"]["textos"][0]
        codigo, r = quita(["347"], seguro=True)
        assert codigo == 200 and "pregunta" not in r and "347" not in b.otros_presentados[2026]
        assert copias.lista(b)[0]["motivo"] == "antes de quitar la marca de presentado: 347 de 2026"
        assert quita(["190"])[1]["ok"] and "190" not in b.otros_presentados[2026]  # la que no tiene nada que perder, sin preguntar
        rectificar.presentada(b, 2026, 4, "303", {"justificante": N303, "iban": "", "devuelta": None}, LUEGO)
        sustitutivas.presentada(b, 2026, "390", justificante=N390, hoy=LUEGO)
        cambia(b, "C-1", 3000)  # corregido una vez, y otra vez por corregir: no se quita, y se dice sin preguntar antes
        codigo, r = quita(["390"])
        assert codigo == 409 and r["error"].startswith("El 390 de 2026 tiene declaraciones corregidas: deshaz antes sus correcciones")
    finally:
        p.s.shutdown()
        p.s.server_close()


def test_la_pregunta_de_quitar_su_marca_en_cada_pagina(b, tmp_path):
    """Se pregunta donde se ha pulsado, «Dejarlo como está» no toca nada y «Ir a corregirlo» lleva a su sitio."""
    from test_repaso_datos import Pantalla
    from ventanas import ventanas

    cambia(b, "C-1", 2000)
    p = Pantalla(b)
    try:
        r = ventanas(tmp_path, """
          const sale = {}, quitar = v => v.boton('Quitar la marca de todos modos'), pregunta = v => v.dice('pregunta');
          let v = await ventana(url + '/resumen');
          v.$('marcados').open = true;
          const suya = () => v.todos('#marcados li').find(li => li.textContent.startsWith('347'));
          await v.pulsa(v.boton('Quitar la marca', suya()));
          sale.inicio = [pregunta(v), suya().contains(v.$('pregunta'))];
          await v.pulsa(v.boton('Dejarlo como está'));
          sale.dejado = [pregunta(v), Boolean(suya()), v.avisos.length];
          await v.pulsa(v.boton('Quitar la marca', suya()));
          await v.pulsa(quitar(v));
          sale.quitada = [Boolean(suya()), v.avisos];
          v = await ventana(url + '/trimestre#2026/4');
          const del390 = () => v.uno('#modelos section[data-cual="390"]');
          await v.pulsa(v.boton('Quitar la marca de presentado', del390()));
          sale.trimestre = pregunta(v);
          await v.pulsa(v.boton('Ir a corregirlo', v.$('pregunta')));
          sale.fue = v.fue.map(x => new URL(x).pathname + new URL(x).hash);
          await v.pulsa(v.boton('Quitar la marca de presentado', del390()));
          await v.pulsa(quitar(v));
          sale.del390 = [v.dice(del390().querySelector('button')), v.avisos];
          v = await ventana(url + '/anual#2026');
          await v.pulsa(v.boton('quita la marca', v.$('hecho190')));
          sale.del190 = [pregunta(v), v.avisos];
          return sale;""", url=f"http://127.0.0.1:{p.s.server_port}")
    finally:
        p.s.shutdown()
        p.s.server_close()
    assert "el 347 (cambia una línea)" in r["inicio"][0] and r["inicio"][1] and r["dejado"] == ["", True, 0] and r["quitada"] == [False, ["Marca quitada."]]
    assert "el 390 (cambian " in r["trimestre"] and r["fue"] == ["/anual#2026/corregir"] and r["del390"] == ["Ya he presentado el 390", ["Marca quitada."]]
    assert r["del190"] == ["", ["Marca quitada."]] and list(b.otros_presentados[2026]) == ["180"]


def test_lo_marcado_antes_de_guardar_lo_que_decia(b):
    """Las marcas de antes solo llevan el día: no se puede comparar, pero sí cambiar."""
    como_antes(b)
    b.otros_presentados = {2026: {"347": "2027-02-10", "190": "2027-01-20"}}
    c = b.cierres
    del c[2026][4]["390"]
    b.cierres = c
    cambia(b, "C-1", 2000)
    assert {m: (x["sin_foto"], x["filas"]) for m, x in hay(b).items()} == {"390": (True, []), "190": (True, []), "347": (True, [])} and avisos(b) == []
    assert not sustitutivas.pendientes(b, 2026) and sustitutivas.fichero(b, 2026, "347", N347)[0].is_file()
    sustitutivas.presentada(b, 2026, "347", hoy=LUEGO, igual=True)  # «lo que se presentó ya llevaba este cambio»: desde ahora sí se sabe lo que dice
    assert not hay(b)["347"]["sin_foto"] and b.otros_presentados[2026]["347"]["dia"] == "2027-02-10"
    cambia(b, "C-1", 3000)
    assert [f["hacer"] for f in hay(b)["347"]["filas"]] == ["cambiar"]
    sustitutivas.deshacer(b, 2026, "347")
    assert hay(b)["347"]["sin_foto"] and b.otros_presentados[2026]["347"] == {"dia": "2027-02-10"}


def test_lo_que_no_consta_como_presentado_no_se_sustituye(b, tmp_path):
    with pytest.raises(rectificar.NoSePuede, match="no consta como presentado"):
        sustitutivas.fichero(b, 2026, "184", "1842026000001")
    cambia(b, "C-1", 2000)
    f, _ = sustitutivas.fichero(b, 2026, "347", N347)
    cuentas.presentar_aparte(b, 2026, ["347"], si=False)
    cuentas.ficheros_anual(b, 2026)
    assert not f.exists()  # el fichero que ya no toca se quita: no se presenta por error


def test_se_dice_en_todas_partes(b):
    cambia(b, "C-1", 2000)
    rectificar.presentada(b, 2026, 4, "303", {"justificante": N303, "iban": "", "devuelta": None}, LUEGO)
    assert por_trimestres(b) == []
    (x,) = [c for c in inicio(b, hoy=LUEGO)["pendiente"] if "salen distintas" in c["texto"]]
    assert (x["n"], x["dicho"], x["enlace"]) == (2, "2 declaraciones presentadas que ahora salen distintas: 390 de 2026 y más", "/anual#2026/corregir")
    (x,) = [c for c in para_decidir(b, LUEGO)["cosas"] if c.get("corregir")]
    assert x["enlace"] == "/anual#2026/corregir" and x["gravedad"] == "revisa" and x["enlace_texto"] == "Ir a corregirlo"
    (x,) = [p for p in pasos(b, LUEGO)["pasos"] if p["tipo"] == "corregir"]
    assert x["boton"] == "Corregirlo" and "no se paga nada" in x["detalle"]
    (x,) = [p for p in cierre(b, 2026) if p["que"].startswith("Lo presentado dice lo mismo")]
    assert x["estado"] == "falta" and x["donde"] == "/anual#2026/corregir" and "347: cambia una línea" in x["detalle"]


def test_desde_la_pantalla(b):
    from test_repaso_datos import Pantalla

    cambia(b, "C-1", 2000)
    p = Pantalla(b)
    try:
        def manda(hacer, modelo="347", **k):
            return p.pedir("POST", "/api/anual/corregir", {"año": 2026, "modelo": modelo, "hacer": hacer, **k})

        assert manda("fichero", justificante="1")[0] == 409 and manda("fichero", modelo="303")[0] == 404 and manda("borrar")[0] == 404
        codigo, r = manda("fichero", justificante=N347)
        assert codigo == 200 and r["fichero"] == "2026_347_sustitutiva.347" and r["problemas"] == []
        codigo, r = manda("presentada", via="fichero", justificante=N347)
        assert codigo == 200 and [x["filas"] for x in r["sustituir"] if x["modelo"] == "347"] == [[]]
        codigo, r = manda("deshacer")
        assert codigo == 200 and [x["cambian"] for x in r["sustituir"] if x["modelo"] == "347"] == ["cambia una línea"]
        assert manda("deshacer")[0] == 409
    finally:
        p.s.shutdown()
        p.s.server_close()


def test_en_la_terminal(b, capsys, monkeypatch):
    from facturas.__main__ import main

    def orden(*x):
        monkeypatch.setattr("sys.argv", ["facturas", "corregir", str(b.carpeta), "2026", *x])
        try:
            main()
        except SystemExit as e:
            return str(e)
        return capsys.readouterr().out

    cambia(b, "C-1", 2000)
    dicho = orden()
    assert "El 347, presentado el 10/02/2027: ahora cambia una línea." in dicho and "Total del año, 6.050,00 € → 7.260,00 €" in dicho
    assert "Corrige antes el 303 del 4.º trimestre de 2026" in dicho and "El 190, presentado el 10/02/2027: igual que ahora." in dicho
    assert "--via" in orden("347") and "«Cargar la declaración presentada»" in orden("347", "--via", "formulario") and "se corrigen aquí" in orden("303")
    assert "2026_347_sustitutiva.347" in orden("347", "--justificante", N347)
    assert "Apuntado" in orden("347", "--via", "fichero", "--justificante", N347, "--presentada") and "con otro, que sustituye al 3472026000001" in orden()
    assert "Deshecho" in orden("347", "--deshacer")


def test_el_184_de_una_comunidad(tmp_path):
    """Lo de todos y lo de cada uno."""
    from medicion.casos import _modulo

    _modulo("comunidad").crear(tmp_path / "c")
    from facturas.bandeja import Bandeja

    b = Bandeja(tmp_path / "c")
    entra(b, "C-1", "2026-12-20", 1000)
    cuentas.presentar(b, 2026, 4)
    cuentas.presentar_aparte(b, 2026, ["184"], hoy=DIA)
    assert not hay(b)["184"]["filas"]
    cambia(b, "C-1", 2000)
    todos, *uno = hay(b)["184"]["filas"]
    assert todos["quien"] == "Lo de todos" and ("Gastos", 1000) in [(c["que"], round(c["es"] - c["era"], 2)) for c in todos["cambios"]]
    assert len(uno) == 3 and all(c["que"] in ("Le toca", "Difícil justificación") for f in uno for c in f["cambios"])
    f, _ = sustitutivas.fichero(b, 2026, "184", "1842026000001")
    assert f.read_bytes()[107:135] == b"1842026000002 S1842026000001"
