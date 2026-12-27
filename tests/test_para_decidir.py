import json
from datetime import date

from facturas.despacho import Despacho
from facturas.mcp import Servidor
from facturas.para_decidir import ver
from facturas.propuestas import Propuestas
from test_pantalla import BUENA, b, dos, meter, pedir  # noqa: F401 (fixtures)
from test_propuestas import cosas, estado  # noqa: F401 (fixtures)
from tests.ventanas import ventanas

HOY = date(2026, 3, 10)  # el 1T de 2026 está abierto: lo que es de él impide presentar


def por_id(r):
    return {c["id"]: c for c in r["cosas"]}


def test_junta_facturas_banco_y_plazos(b, cosas):  # noqa: F811
    r = ver(b, hoy=HOY)
    c = por_id(r)
    f = c[f"factura:{cosas['dudosa']}"]
    assert f["gravedad"] == "antes" and f["motivos"] and f["propone"] is None
    assert [a["accion"] for a in f["acciones"]] == ["apartar"] and f[
        "enlace"
    ] == f"/#{cosas['dudosa']}"
    cargo = c[
        f"banco:{cosas['cargo']}"
    ]  # 1.100 €: el mismo importe que la factura aprobada
    assert (
        cargo["propone"]["quien"] == "emparejamiento del banco"
        and "F-0013" in cargo["propone"]["texto"]
    )
    assert cargo["acciones"] == [
        {"accion": "casar", "texto": "Casar", "datos": {"facturas": [cosas["buena"]]}}
    ]
    assert c[f"banco:{cosas['raro']}"]["motivos"] == ["No casa con ninguna factura."]
    assert f"banco:{cosas['entrada']}" in c
    assert any(x["tipo"] == "plazo" and "1T de 2026" in x["titulo"] for x in r["cosas"])
    # de lo más grave a lo menos, y nada repetido
    assert [x["gravedad"] for x in r["cosas"]] == sorted(
        (x["gravedad"] for x in r["cosas"]), key=("antes", "revisa", "ojo").index
    )
    assert len(c) == len(r["cosas"]) and not any(
        x["titulo"].startswith("Facturas sin revisar") for x in r["cosas"]
    )
    assert (
        r["cuenta"]["factura"] == 1 and r["cuenta"]["banco"] == 3 and r["graves"] >= 1
    )


def test_la_propuesta_del_agente_va_en_su_cosa(b, cosas):  # noqa: F811
    p = Propuestas(b)
    i = p.proponer(
        "factura_aprobar",
        cosas["dudosa"],
        {"datos": {"total": 1100}},
        "El total del papel es 1.100,00",
        "agente:x",
    )["id"]
    j = p.proponer(
        "banco_sin_factura",
        cosas["raro"],
        {"gasto": "G24"},
        "Comisión del banco",
        "agente:x",
    )["id"]
    c = por_id(ver(b, hoy=HOY))
    f = c[f"factura:{cosas['dudosa']}"]["propone"]
    assert (
        f["propuesta"] == i
        and f["quien"] == "agente:x"
        and f["porque"] == ["El total del papel es 1.100,00"]
    )
    assert f["cambios"] == [{"campo": "Total", "antes": 7, "despues": 1100}]  # el IVA (10 y 10.0) no cambia
    assert c[f"banco:{cosas['raro']}"]["propone"]["propuesta"] == j
    assert not any(k.startswith("propuesta:") for k in c)  # no sale dos veces
    assert [a["accion"] for a in c[f"factura:{cosas['dudosa']}"]["acciones"]] == [
        "aceptar_propuesta",
        "rechazar_propuesta",
    ]


def test_la_otra_lectura_se_propone(b):  # noqa: F811
    from test_pantalla import BUENA, meter

    i = meter(b, "uno", contraste={**BUENA, "total": 1110}, escaneo=True)
    (f,) = [x for x in ver(b, hoy=HOY)["cosas"] if x["tipo"] == "factura"]
    assert f["objetivo"] == i and f["propone"]["quien"] == "segunda lectura"
    assert f["propone"]["cambios"] == [
        {"campo": "Total", "antes": 1100, "despues": 1110}
    ]
    assert (
        f["acciones"][0]["accion"] == "aprobar"
        and f["acciones"][0]["datos"]["total"] == 1110
    )


def test_pantalla_y_lo_que_se_hace_desde_ella(b, cosas, pedir):  # noqa: F811
    assert pedir("GET", "/decidir")[0] == 200 and pedir("GET", "/decidir.js")[0] == 200
    codigo, r = pedir("GET", "/api/decidir")
    assert codigo == 200 and r["cuenta"]["banco"] == 3
    cargo = por_id(r)[f"banco:{cosas['cargo']}"]
    # «Casar» va por la misma ruta que en «Banco»
    assert (
        pedir(
            "POST",
            "/api/banco/unir",
            {"id": cargo["objetivo"], **cargo["acciones"][0]["datos"]},
        )[0]
        == 200
    )
    assert f"banco:{cosas['cargo']}" not in por_id(pedir("GET", "/api/decidir")[1])
    assert pedir("POST", "/api/apartar", {"id": cosas["dudosa"]})[0] == 200
    assert estado(b)[
        cosas["dudosa"]
    ] == "apartada" and f"factura:{cosas['dudosa']}" not in por_id(
        pedir("GET", "/api/decidir")[1]
    )


def test_el_agente_ve_la_misma_cola(b, cosas, tmp_path):  # noqa: F811
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar", b.carpeta)
    s = Servidor(d)
    assert "para_decidir" in {h["name"] for h in s._herramientas()}
    r = s.atender(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "para_decidir",
                "arguments": {"cliente": "bar", "fecha": HOY.isoformat()},
            },
        }
    )["result"]
    assert not r["isError"]
    v = json.loads(r["content"][0]["text"])
    assert [c["id"] for c in v["cosas"]] == [c["id"] for c in ver(b, hoy=HOY)["cosas"]]
    assert not any(
        "enlace" in c or "datos" in c or "llano" in c or "marca" in c or any("datos" in a for a in c["acciones"])
        for c in v["cosas"]
    )


def test_con_el_dia_en_un_año_que_el_programa_aun_no_lleva(b):  # noqa: F811
    """Con una versión vieja y el día ya en un año del que no tiene tablas, el próximo plazo es de ese año y no hay cuentas que mirar:
    la cola sale igual (antes fallaba entera, y con ella «Inicio» en «paso a paso» y el agente)."""
    from facturas.trimestre import AÑOS

    r = ver(b, hoy=date(max(AÑOS) + 1, 2, 10))
    assert isinstance(r["cosas"], list) and not any(x["tipo"] == "aviso" for x in r["cosas"])


def test_lo_que_vence_en_pocos_dias_va_lo_primero(b):  # noqa: F811
    """El último día del plazo, los modelos que vencían salían los últimos, en gris y como «Para saber», detrás de avisos sin importancia."""
    from test_limites import apunta

    apunta(b, 2026, "ingresos", 11, base="100", tipo="21")

    def plazo(dia):
        """(en qué sitio, su gravedad, lo que se lee) del 303 y el 130 del 4.º trimestre (el 390, que vence con ellos, va en su línea)."""
        cosas = [c for c in ver(b, hoy=dia)["cosas"] if not c.get("vencido")]
        return next((n, c["gravedad"], c["rotulo"]) for n, c in enumerate(cosas) if c["tipo"] == "plazo" and "303" in c["modelos"])
    assert plazo(date(2027, 2, 1)) == (0, "antes", "Vence hoy") and plazo(date(2027, 1, 31)) == (0, "antes", "Vence mañana")
    assert plazo(date(2027, 1, 29)) == (0, "antes", "Quedan 3 días") and plazo(date(2027, 1, 28))[1:] == ("revisa", "Quedan 4 días")
    # sale a pagar: si se domicilia hay que presentarlo hasta el 27, así que se avisa antes
    assert plazo(date(2027, 1, 24))[1] == "revisa" and plazo(date(2027, 1, 20))[1:] == ("ojo", "Quedan 12 días") and plazo(date(2027, 1, 20))[0] > 0
    sin_pagar = [c for c in ver(b, hoy=date(2027, 1, 24))["cosas"] if c["tipo"] == "plazo" and "347" in c["modelos"]]
    assert sin_pagar == []  # acabado el año sin que nadie pase de 3.005,06 €, no hay 347 que presentar


def test_lo_mismo_no_sale_dos_veces(b, monkeypatch):  # noqa: F811
    """Un mes antes de que la versión caducara, el aviso salía como del trimestre (con un enlace al trimestre, donde no se arregla nada) y otra vez como pendiente. Y lo del banco sin
    explicar, cada movimiento y además cuántos eran."""
    from facturas import cuentas, pasos, version
    from facturas.banco import Banco
    from test_limites import apunta

    apunta(b, 2026, "ingresos", 2, base="100", tipo="21")
    Banco(b).meter("e.csv", b"Fecha;Concepto;Importe\n03/01/2026;COSA RARA;-24,00\n29/03/2026;ALGO QUE ENTRA;55,00")  # el trimestre entero: si no, de las entradas no se dice nada
    dichos = [x for _, x in cuentas.mirar(b, 2026, 1)["avisos"]]
    assert sum(x.startswith("En el banco hay ") for x in dichos) == 2  # en el trimestre, sí
    cosas = ver(b, hoy=HOY)["cosas"]
    assert sum(c["tipo"] == "banco" for c in cosas) == 2 and not [c for c in cosas if c["titulo"].startswith("En el banco hay ")]
    # la versión: vale hasta dentro de unos días, o ya no
    hoy = date.today()
    for hasta, gravedad in ((date.fromordinal(hoy.toordinal() + 9), "revisa"), (date.fromordinal(hoy.toordinal() - 1), "antes")):
        monkeypatch.setattr(version, "vale_hasta", lambda *_, d=hasta: d)
        (c,) = [c for c in ver(b, hoy=HOY)["cosas"] if c["titulo"].startswith("Esta versión de ")]
        assert (c["tipo"], c["gravedad"], c["enlace"], c["enlace_texto"]) == ("aviso", gravedad, "/ayuda#actualizar", "Cómo se actualiza")
        assert f"{hasta:%d/%m/%Y}" in c["llano"] and "AEAT" not in c["llano"] and "la sede" not in c["llano"]
        assert [p["enlace"] for p in pasos.ver(b, HOY)["pasos"] if "ersión" in p["titulo"]] == ["/ayuda#actualizar"]


def test_vender_a_la_ue_no_deja_el_trimestre_sin_poder_presentarse(tmp_path):
    """«Has vendido a empresas de otros países…: hay que presentar un resumen (modelo 349)» salía como algo que impide presentar, con un «Arreglarlo» y nada que arreglar: el trimestre de
    quien vende a la UE nunca estaba listo. Lo que le falta al 349 sí lo impide."""
    from facturas import cuentas, demo, pasos
    from facturas.bandeja import Bandeja

    b = Bandeja(demo.crear("estudio", tmp_path / "c"))  # noqa: F811
    año, t = cuentas.por_defecto()
    p = next(p for q in range(t, 0, -1) if (p := cuentas.mirar(b, año, q))["d349"])
    assert [g for g, x in p["avisos"] if x.startswith("Modelo 349: hay operaciones")] == ["ojo"]
    assert not [s for s in pasos.ver(b)["pasos"] if "349" in s["titulo"]]


def test_el_nombre_para_hacienda_se_pide_antes(b):  # noqa: F811
    """Sin él no sale ningún fichero, y se pedía por primera vez al preparar el trimestre."""
    from facturas import pasos
    from facturas.cuentas import guardar_terceros
    from test_limites import apunta

    apunta(b, 2026, "ingresos", 11, base="100", tipo="21")
    b.guardar_hoja(2026, b.hoja(2026) | {"version": 1})
    hoy = date(2026, 12, 21)
    c = por_id(ver(b, hoy))["falta:nombre"]
    assert (c["gravedad"], c["enlace"], c["enlace_texto"]) == ("revisa", "/anual#2026/quien", "Ir a escribirlo") and c["llano"].startswith("Escribe tus apellidos y tu nombre")
    tipos = [(s["tipo"], s["titulo"], s["boton"]) for s in pasos.ver(b, hoy)["pasos"]]
    assert ("nombre", "Escribe tus apellidos y tu nombre como los tiene Hacienda", "Escribirlos") in tipos and tipos[-1][0] == "preparar"
    assert por_id(ver(b, date(2027, 2, 10)))["falta:nombre"]["enlace"] == "/anual#2026/quien"  # el año que se está cerrando, no el que empieza
    guardar_terceros(b, 0, {}, {"nombre": "Ficticio Gómez, Pedro"})
    assert "falta:nombre" not in por_id(ver(b, hoy))
    h = b.hoja(2026)
    guardar_terceros(b, 1, {}, {"nombre": "Bar"})
    b.guardar_hoja(2026, h | {"datos": h["datos"] | {"forma": "sociedad"}})
    assert "falta:nombre" not in por_id(ver(b, hoy))  # el de una sociedad va entero


def test_cada_cosa_tambien_sin_jerga(b):  # noqa: F811
    """En los niveles llanos la cola decía los avisos con sus casillas y los plazos con sus números, y «Inicio» y el trimestre, sin jerga."""
    from facturas import niveles
    from test_limites import apunta

    apunta(b, 2026, "ingresos", 11, base="100", tipo="21")
    d = {c["id"]: c for c in ver(b, hoy=date(2026, 12, 21))["cosas"]}
    avisos = [c for c in d.values() if c["tipo"] == "aviso"]
    assert avisos and all(c.get("llano", c["titulo"]) == niveles.aviso(c["titulo"]) for c in avisos) and any("llano" in c for c in avisos)
    plazo = next(c for c in d.values() if c["tipo"] == "plazo" and "303" in c["modelos"])
    assert plazo["titulo"] == "303, 130 del 4T de 2026: hasta el 01/02/2027"
    assert plazo["llano"] == "IVA del trimestre (303) e IRPF a cuenta (130), de octubre a diciembre de 2026: hasta el 1 de febrero" and "explica" not in plazo
    resumen_iva = next(c for c in d.values() if c["tipo"] == "plazo" and c["modelos"] == ["390"])
    assert resumen_iva["llano"] == "Resumen del IVA del año (390), del año 2026: hasta el 1 de febrero" and resumen_iva["enlace_texto"] == "Ver el trimestre"
    vencido = next(c for c in ver(b, hoy=date(2027, 2, 10))["cosas"] if c.get("vencido"))
    assert vencido["llano"] == "Presenta lo de octubre a diciembre de 2026" and "Hacienda cobra un recargo" in vencido["explica"]


def test_dos_en_para_decidir_con_lo_mismo_delante(b, dos, tmp_path_factory):  # noqa: F811
    """La cola también decide facturas y movimientos: lo que ya ha decidido otra persona no se pisa, ni al deshacer lo de uno."""
    from facturas.banco import Banco

    _, donde, _ = dos
    uno = meter(b, "uno", {**BUENA, "numero_factura": ""})
    Banco(b).meter("e.csv", b"Fecha;Concepto;Importe\n05/03/2026;SEGURO DEL LOCAL;-240,00")
    r = ventanas(tmp_path_factory.mktemp("v"), """
      const abre = quien => ventana(donde[quien] + '/decidir#factura:' + uno), eva = await abre('eva'), luis = await abre('luis'), sale = {};
      const cosas = v => v.eval('datos.cosas.filter(c => ["factura", "banco"].includes(c.tipo)).map(c => c.tipo)'), titulo = v => v.dice(v.uno('#detalle h2'));
      await eva.pulsa(eva.boton('Apartar', eva.$('detalle')));
      sale.eva = [eva.avisos.at(-1), eva.pedido.at(-1)];
      await luis.pulsa(luis.boton('Apartar', luis.$('detalle')));  // lo mismo: no estorba
      sale.igual = luis.avisos.at(-1);
      await luis.pulsa(luis.boton('Deshacer', luis.$('aviso')));
      sale.deshecha = [luis.avisos.at(-1), cosas(luis).length];
      await eva.pulsa(eva.boton('Deshacer', eva.$('aviso')));  // ya está como quería: tampoco estorba
      sale.ya = eva.avisos.at(-1);
      await eva.pulsa(eva.boton('Apartar', eva.$('detalle')));
      await luis.eval('pedir')('aprobar', { id: uno, datos: buena, con_avisos: true });
      await eva.pulsa(eva.boton('Deshacer', eva.$('aviso')));  // el de lo que hizo ella, y Luis ya ha dicho otra cosa
      sale.tarde = eva.avisos.at(-1);
      return sale;""", donde=donde, uno=uno, buena=BUENA)
    assert r["eva"][0].startswith("Apartada: ") and r["eva"][1] == ["/api/apartar", {"id": uno, "visto": ""}] and r["igual"].startswith("Apartada: ")
    assert r["deshecha"] == ["Deshecho.", 2] and r["ya"] == "Deshecho." and r["tarde"].startswith("Luis la aprobó hoy a la") and b.una(uno)["estado"] == "aprobada"
