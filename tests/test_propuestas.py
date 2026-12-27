import json
import shutil

import pytest

from facturas.banco import Banco
from facturas.despacho import Despacho
from facturas.mcp import Servidor
from facturas.propuestas import NoSePuede, Propuestas
from test_pantalla import BUENA, b, meter, pedir  # noqa: F401 (fixtures)


def estado(b):
    return {x["id"]: x["estado"] for x in b.todas()}


@pytest.fixture
def cosas(b):
    """Una factura por revisar, otra aprobada y un extracto con un cargo que la paga sin nombrarla, otro raro y una entrada."""
    dudosa = meter(b, "dudosa", {**BUENA, "numero_factura": "F-0099", "total": 7})
    buena = meter(b, "buena", {**BUENA, "numero_factura": "F-0013"})
    if estado(b)[buena] != "sola":
        b.decidir(buena, "aprobada", {**BUENA, "numero_factura": "F-0013"})
    Banco(b).meter(
        "e.csv",
        "Fecha;Concepto;Importe\n05/02/2026;ALGO RARO;-1100\n06/02/2026;OTRA COSA;-5\n07/02/2026;BIZUM DE ALGUIEN;+50\n".encode(),
    )
    movs = {m["texto"]: m for m in Banco(b).ver()["movimientos"]}
    return {
        "dudosa": dudosa,
        "buena": buena,
        "cargo": movs["ALGO RARO"]["id"],
        "raro": movs["OTRA COSA"]["id"],
        "entrada": movs["BIZUM DE ALGUIEN"]["id"],
    }


def test_proponer_no_cambia_nada_y_aceptar_si(b, cosas):
    p = Propuestas(b)
    antes = estado(b)
    r = p.proponer(
        "factura_aprobar",
        cosas["dudosa"],
        {"datos": {"total": 1100}},
        "El total del papel es 1.100,00",
        "agente:x",
        "s1",
        "conv-7",
    )
    assert r["estado"] == "pendiente" and estado(b) == antes and p.pendientes() == 1
    (v,) = p.ver("pendiente")
    assert (
        v["sigue_igual"]
        and v["datos"]["antes"]["total"] == 7
        and v["datos"]["datos"]["total"] == 1100
        and v["conversacion"] == "conv-7"
    )
    assert p.aceptar(r["id"]) == {"hecho": True}
    assert (
        estado(b)[cosas["dudosa"]] == "aprobada"
        and next(x for x in b.todas() if x["id"] == cosas["dudosa"])["datos"]["total"]
        == 1100
    )
    (v,) = p.ver("aceptada")
    assert v["decidida_por"] == "persona" and p.pendientes() == 0
    with pytest.raises(NoSePuede):
        p.aceptar(r["id"])  # ya no está pendiente
    with pytest.raises(NoSePuede):
        p.proponer(
            "factura_apartar", cosas["dudosa"], {}, "no es", "agente:x"
        )  # ya no está por revisar


def test_caduca_si_alguien_lo_decide_antes(b, cosas):
    p = Propuestas(b)
    r = p.proponer(
        "factura_apartar",
        cosas["dudosa"],
        {},
        "Es un presupuesto, no una factura",
        "agente:x",
    )
    b.decidir(cosas["dudosa"], "aprobada", {**BUENA, "numero_factura": "F-0099"})  # una persona la decide en la pantalla
    assert not p.ver("pendiente")[0]["sigue_igual"]
    with pytest.raises(NoSePuede):
        p.aceptar(r["id"])
    assert (
        p.ver("caducada")[0]["id"] == r["id"]
        and estado(b)[cosas["dudosa"]] == "aprobada"
    )


def test_una_por_objetivo_motivo_y_retirar(b, cosas):
    p = Propuestas(b)
    with pytest.raises(NoSePuede):
        p.proponer("factura_apartar", cosas["dudosa"], {}, "  ", "agente:x")
    uno = p.proponer("factura_apartar", cosas["dudosa"], {}, "a", "agente:x")["id"]
    dos = p.proponer(
        "factura_aprobar", cosas["dudosa"], {"datos": {"total": 1100}}, "b", "agente:x"
    )["id"]
    assert [x["id"] for x in p.ver("pendiente")] == [dos] and p.ver("retirada")[0][
        "nota"
    ] == "sustituida por otra"
    p.retirar(dos, "agente:x")
    with pytest.raises(NoSePuede):
        p.retirar(dos, "agente:x")
    p.proponer("factura_apartar", cosas["dudosa"], {}, "c", "agente:x")
    p.rechazar(p.ver("pendiente")[0]["id"], "Sí es del negocio")
    assert (
        p.ver("rechazada")[0]["nota"] == "Sí es del negocio"
        and uno
        and estado(b)[cosas["dudosa"]] == "revisar"
    )


def test_aprobar_con_avisos_pide_confirmacion(b, cosas):
    p = Propuestas(b)
    r = p.proponer(
        "factura_aprobar",
        cosas["dudosa"],
        {"datos": {"total": 5}},
        "creo que es 5",
        "agente:x",
    )
    assert r["avisos"]
    assert p.ver("pendiente")[0]["avisos"] == r["avisos"]
    assert "avisos" in p.aceptar(r["id"]) and estado(b)[cosas["dudosa"]] == "revisar"
    assert (
        p.aceptar(r["id"], con_avisos=True) == {"hecho": True}
        and estado(b)[cosas["dudosa"]] == "aprobada"
    )


def test_banco(b, cosas):
    p, banco = Propuestas(b), Banco(b)
    with pytest.raises(NoSePuede):
        p.proponer(
            "banco_unir",
            cosas["entrada"],
            {"facturas": [cosas["buena"]]},
            "x",
            "agente:x",
        )  # una entrada no paga facturas
    with pytest.raises(NoSePuede):
        p.proponer(
            "banco_unir",
            cosas["cargo"],
            {"facturas": [cosas["dudosa"]]},
            "x",
            "agente:x",
        )  # por revisar: aún no cuenta
    with pytest.raises(NoSePuede):
        p.proponer(
            "banco_entrada", cosas["entrada"], {"clase": "inventada"}, "x", "agente:x"
        )
    u = p.proponer(
        "banco_unir",
        cosas["cargo"],
        {"facturas": [cosas["buena"]]},
        "Mismo importe, 2 días después",
        "agente:x",
    )
    e = p.proponer(
        "banco_entrada",
        cosas["entrada"],
        {"clase": "venta"},
        "Bizum de un cliente del bar",
        "agente:x",
    )
    s = p.proponer(
        "banco_sin_factura", cosas["raro"], {"gasto": "G24"}, "Comisión", "agente:x"
    )
    assert not (u["avisos"] or e["avisos"] or s["avisos"])
    estados = {m["id"]: m["estado"] for m in banco.ver()["movimientos"]}
    assert (
        estados[cosas["cargo"]] == "mirar" and estados[cosas["entrada"]] == "cobro"
    )  # nada cambia todavía
    for x in (u, e, s):
        assert p.aceptar(x["id"]) == {"hecho": True}
    v = {m["id"]: m for m in banco.ver()["movimientos"]}
    assert (
        v[cosas["cargo"]]["estado"],
        v[cosas["entrada"]]["estado"],
        v[cosas["raro"]]["estado"],
    ) == ("factura", "entrada", "no_lleva")
    assert all(
        v[k]["persona"] for k in ("cargo", "entrada", "raro") for k in [cosas[k]]
    )
    with pytest.raises(NoSePuede):
        p.proponer(
            "banco_sin_factura", cosas["raro"], {"gasto": ""}, "x", "agente:x"
        )  # ya lo decidió una persona


def test_pantalla(b, cosas, pedir):  # noqa: F811
    p = Propuestas(b)
    r = p.proponer(
        "factura_aprobar",
        cosas["dudosa"],
        {"datos": {"total": 5}},
        "creo que es 5",
        "agente:x",
    )
    assert (
        pedir("GET", "/propuestas")[0] == 200
        and pedir("GET", "/propuestas.js")[0] == 200
    )
    assert pedir("GET", "/api/propuestas")[1]["propuestas"][0]["id"] == r["id"]
    assert any(
        c["enlace"] == "/propuestas"
        for c in pedir("GET", "/api/resumen")[1]["pendiente"]
    )
    assert "avisos" in pedir("POST", "/api/propuestas/aceptar", {"id": r["id"]})[1]
    assert pedir(
        "POST", "/api/propuestas/aceptar", {"id": r["id"], "con_avisos": True}
    )[1] == {"hecho": True}
    assert (
        pedir("POST", "/api/propuestas/rechazar", {"id": r["id"]})[0] == 409
    )  # ya no está pendiente
    assert (
        pedir("POST", "/api/propuestas/aceptar", {"id": r["id"]}, **{"X-Facturas": ""})[
            0
        ]
        == 403
    )


def test_mcp(b, cosas, tmp_path):
    d = Despacho(tmp_path / "conf" / "despacho.json")
    d.alta("bar", b.carpeta)
    s = Servidor(d)
    s.atender(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {"clientInfo": {"name": "prueba"}},
        }
    )

    def llamar(nombre, **a):
        r = s.atender(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": nombre, "arguments": {"cliente": "bar", **a}},
            }
        )["result"]
        return r["isError"], (
            r["content"][0]["text"]
            if r["isError"]
            else json.loads(r["content"][0]["text"])
        )

    herramientas = {
        h["name"]: h
        for h in s.atender({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})[
            "result"
        ]["tools"]
    }
    assert (
        not herramientas["proponer_factura"]["annotations"]["readOnlyHint"]
        and not herramientas["proponer_factura"]["annotations"]["destructiveHint"]
    )
    assert (
        "Factura F-0012"
        in llamar("texto_factura", factura_id=cosas["dudosa"])[1]["texto"]
    )
    bp = llamar("banco_pendiente")[1]
    cargo = next(m for m in bp["movimientos"] if m["id"] == cosas["cargo"])
    assert (
        cargo["opciones"][0][0]["factura_id"] == cosas["buena"]
        and "venta" in bp["clases_entrada"]
    )

    assert llamar("proponer_factura", factura_id=cosas["dudosa"], accion="apartar")[
        0
    ]  # sin motivo
    ok, r = llamar(
        "proponer_factura",
        factura_id=cosas["dudosa"],
        accion="aprobar",
        datos={"total": 1100},
        motivo="El papel dice 1.100",
        conversacion="c-1",
    )
    assert (
        not ok
        and r["estado"] == "pendiente"
        and estado(b)[cosas["dudosa"]] == "revisar"
    )
    assert not llamar(
        "proponer_banco",
        movimiento_id=cosas["cargo"],
        accion="unir",
        facturas=[cosas["buena"]],
        motivo="Mismo importe",
    )[0]
    (pf, pb) = sorted(
        llamar("propuestas", estado="pendiente")[1]["propuestas"], key=lambda x: x["id"]
    )
    assert pf["quien"] == "agente:prueba" and pb["tipo"] == "banco_unir"
    assert (
        not llamar("retirar_propuesta", id=pb["id"])[0]
        and llamar("retirar_propuesta", id=pb["id"])[0]
    )
    Propuestas(b).rechazar(pf["id"], "No: es 1.010")
    assert (
        llamar("propuestas", estado="rechazada")[1]["propuestas"][0]["nota"]
        == "No: es 1.010"
    )
    registro = d.registro.read_text()
    assert (
        "proponer_factura" in registro and "c-1" in registro and "1100" not in registro
    )


def test_aceptar_dos_veces_a_la_vez_la_aplica_una_sola(b, cosas):
    """Dos clics seguidos en «Aceptar» (o dos pestañas) llegaban los dos antes de que el primero acabara, y la propuesta se aplicaba dos
    veces. Ahora se deciden de una en una: la segunda ve que ya no está pendiente."""
    import threading
    import time

    r = Propuestas(b).proponer("factura_apartar", cosas["dudosa"], {}, "no es del negocio", "agente:x")
    decidir, veces, sale = b.decidir, [], []

    def despacio(*a, **k):
        veces.append(a)
        time.sleep(0.4)
        return decidir(*a, **k)

    b.decidir = despacio

    def aceptar():
        try:
            sale.append(str(Propuestas(b).aceptar(r["id"])))
        except NoSePuede as e:
            sale.append(str(e))

    hilos = [threading.Thread(target=aceptar) for _ in range(2)]
    for h in hilos:
        h.start()
    for h in hilos:
        h.join()
    assert len(veces) == 1 and sorted(sale) == ["Esa propuesta ya no está pendiente.", "{'hecho': True}"]
    assert estado(b)[cosas["dudosa"]] == "apartada"


def test_las_propuestas_se_deciden_de_una_en_una_tambien_entre_programas(b, cosas):
    """El turno era de un solo programa: el agente (otro proceso) podía retirar una propuesta mientras la pantalla la aplicaba, y quedaba
    hecha y «retirada»; y dos ventanas del programa con la misma carpeta podían aplicarla las dos. Ahora el turno es un cerrojo de la
    carpeta: quien llega segundo espera, y entonces ve que ya está decidida."""
    import subprocess
    import sys
    import threading
    import time

    from facturas import privado

    p = Propuestas(b)
    r = p.proponer("factura_apartar", cosas["dudosa"], {}, "no es del negocio", "agente:x")
    f = b.datos / "propuestas.lock"
    privado.crear_vacio(f)
    sale = []

    def retirar():
        try:
            p.retirar(r["id"], "agente:x")
            sale.append("retirada")
        except NoSePuede as e:
            sale.append(str(e))

    with open(f, "r+") as otro:  # otro programa está decidiendo en esta carpeta
        assert privado.tomar(otro, esperar=False)
        hilo = threading.Thread(target=retirar)
        hilo.start()
        time.sleep(0.3)
        assert hilo.is_alive() and not sale  # espera su turno
        # y un proceso de verdad tampoco entra: no es solo cosa de los hilos de este
        codigo = ("import sys; from pathlib import Path; from facturas import privado\n"
                  "c = open(sys.argv[1], 'r+'); print('libre' if privado.tomar(c, esperar=False) else 'ocupado')")
        assert subprocess.run([sys.executable, "-c", codigo, str(f)], capture_output=True, text=True, check=True).stdout.strip() == "ocupado"
        with b._db() as db:  # mientras, ese otro programa la acepta
            db.execute("UPDATE propuestas SET estado = 'aceptada' WHERE id = ?", (r["id"],))
    hilo.join(10)
    assert sale == [f"No hay ninguna propuesta {r['id']} pendiente hecha por ti."]
    assert p.ver()[0]["estado"] == "aceptada" and ".lock" not in "".join(x.name for x in b.carpeta.iterdir())


def test_la_copia_de_antes_de_aceptar_solo_si_se_va_a_aplicar(b, cosas, pedir):  # noqa: F811
    """La pantalla hace una copia de los datos antes de aceptar una propuesta. La hacía también cuando no se iba a aplicar nada (una con
    avisos por confirmar, una ya decidida), y cada intento echaba del cupo una copia buena."""
    from facturas import copias

    r = Propuestas(b).proponer("factura_aprobar", cosas["dudosa"], {"datos": {"total": 5}}, "creo que es 5", "agente:x")
    antes = [c["motivo"] for c in copias.lista(b)]
    assert "avisos" in pedir("POST", "/api/propuestas/aceptar", {"id": r["id"]})[1]
    assert [c["motivo"] for c in copias.lista(b)] == antes  # falta confirmar: no se ha cambiado nada
    assert pedir("POST", "/api/propuestas/aceptar", {"id": r["id"], "con_avisos": True})[1] == {"hecho": True}
    assert [c["motivo"] for c in copias.lista(b)] == [f"antes de aceptar la propuesta {r['id']}"] + antes
    assert pedir("POST", "/api/propuestas/aceptar", {"id": r["id"], "con_avisos": True})[0] == 409  # ya decidida
    assert len(copias.lista(b)) == len(antes) + 1


@pytest.mark.skipif(not shutil.which("node"), reason="hace falta node para ejecutar el guion de la página")
def test_un_doble_clic_en_la_pagina_manda_una_sola_decision(tmp_path):
    """La página mandaba la decisión una vez por clic: con dos clics seguidos, dos peticiones. Ahora, mientras una está en camino, la
    otra no sale (y el servidor, de todos modos, las decide de una en una)."""
    import subprocess
    from pathlib import Path

    guion = tmp_path / "doble.js"
    guion.write_text("""
const fs = require('fs'), vm = require('vm');
let pedidas = [];
const nada = new Proxy(function () {}, { get: (o, k) => k === 'then' ? undefined : nada, apply: () => nada, set: () => true });
const espera = ms => new Promise(r => setTimeout(r, ms));
const mundo = { avisar: () => {}, nodo: () => nada, $: () => nada, euros: String, fecha: String,
                pedir: async que => { pedidas.push(que); await espera(20); return que === 'propuestas' ? { propuestas: [] } : { hecho: true }; } };
vm.createContext(mundo);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), mundo);
(async () => {
  await espera(60);  // el cargar() del principio
  pedidas = [];
  await Promise.all([1, 2].map(() => vm.runInContext("decidir('aceptar', { id: 1 })", mundo)));
  const a_la_vez = pedidas.filter(x => x === 'propuestas/aceptar').length;
  await vm.runInContext("decidir('aceptar', { id: 2 })", mundo);  // acabada una, se puede decidir otra
  console.log(a_la_vez, pedidas.filter(x => x === 'propuestas/aceptar').length);
})();
""")
    pagina = Path(__file__).parent.parent / "facturas" / "web" / "propuestas.js"
    assert subprocess.run(["node", str(guion), str(pagina)], capture_output=True, text=True, check=True, timeout=60).stdout.split() == ["1", "2"]
