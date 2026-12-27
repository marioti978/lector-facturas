"""Lo que llega de fuera con cualquier cosa dentro: lo que pide y propone el agente, lo que manda un cliente por el portal, los libros y los justificantes de
otro programa y las facturas electrónicas. Se puede decir que no vale, pero no fallar, ni guardar nada fuera de su sitio, ni dejar una pantalla que ya no se
abre. `--solo agente portal libros electronicas`: solo eso."""

import json
import random
import re
import socket
import threading
from collections import Counter
from io import BytesIO
from urllib.parse import quote

from .comun import cif, fallo
from .mundo import AÑO, Mundo
from .teclado import BASURA, LEER, Pantalla, estropea, no_es_un_numero

RAROS = [b"\x00", b"\xff\xfe", b"\n", b"<", b"&", b"\"", b"9" * 40, b"-", b"%PDF-1.4", b"\xc3\x28", b" " * 300, b"NaN", b"\r"]


def _fallos():
    from facturas import fallos

    return [" < ".join(reversed(x["pasos"][-3:])) + " " + x.get("error", "") for x in fallos.leer()]


def _se_abre(p, r, cuantas=5):
    """Las pantallas que ya no se abren, o que dan algo que no es un número."""
    for g in r.sample(LEER, cuantas) if cuantas else LEER:
        codigo, dice = p.pedir(g)
        if codigo != 200 or no_es_un_numero(dice):
            yield f"{g} {'no se abre' if codigo != 200 else 'da algo que no es un número'} ({(_fallos() or [codigo])[-1]})"


def _despacho(m):
    from facturas.despacho import Despacho

    d = Despacho(m.carpeta.parent / "despacho" / "despacho.json")
    if not d.clientes():
        d.alta("cliente", m.b.carpeta)
    return d


def agente(m, notas, pasos=50):
    """Cada herramienta con lo suyo o con casillas cambiadas por cualquier cosa; lo que propone lo acepta una persona."""
    from facturas import mcp
    from facturas.apuntes import GASTOS
    from facturas.banco import Banco

    r, s = random.Random(f"agente {m.semilla}"), mcp.Servidor(_despacho(m))
    for n, (d, _) in enumerate(m.recibidas[:12]):  # unas cuantas por revisar, y un banco con pagos y cobros
        d = d | {"numero_factura": f"R-{n}", "total": d["total"] + (n % 2)}
        (m.carpeta / f"R-{n}.pdf").write_bytes(b"%PDF R-" + str(n).encode())
        m.b.guardar(f"R-{n}", m.carpeta / f"R-{n}.pdf", "un papel", {"leido": d, "visto": True, "coste": 0})
    pagos = []
    for d, _ in m.recibidas[:20]:
        a_quien, importe = f"{r.choice(['Recibo ', 'Transferencia a ', 'Cargo '])}{r.choice([d['emisor'], 'x'])}", f"{-d['total']:.2f}".replace(".", ",")
        pagos.append(f"{d['fecha'][8:]}/{d['fecha'][5:7]}/{AÑO};{a_quien};{importe}")
    Banco(m.b).meter("extracto.csv", "\n".join(["Fecha;Concepto;Importe", *sorted(pagos), f"20/06/{AÑO};Abono TPV;500,00", f"21/06/{AÑO};Transferencia Hotel Ficticio;121,00"]).encode())
    facturas, movimientos = m.b.todas(), [x["id"] for x in Banco(m.b).ver()["movimientos"]]
    una = lambda: r.choice([x for x in facturas if x["id"].startswith("R-")] if r.random() < .7 else facturas)["id"]
    vale = {"cliente": lambda: "cliente", "anio": lambda: r.choice([AÑO, AÑO, AÑO, AÑO - 1, AÑO + 1]), "trimestre": lambda: r.randrange(1, 5), "fecha": lambda: f"{AÑO}-0{r.randrange(1, 10)}-15",
            "limite": lambda: 20, "desde": lambda: 1, "modelo": lambda: r.choice(["303", "130", "131", "111", "115", "309", "349", "369"]), "casilla": lambda: r.choice(["28", "07", "01", "71", "03", "1", "E"]),
            "periodo": lambda: r.choice(["", "abril"]), "de": lambda: r.choice(["", "1"]), "texto": lambda: "La factura de la luz de marzo", "motivo": lambda: "Lo dice el papel", "conversacion": lambda: "c-1",
            "cuenta": lambda: r.choice(["572", "410", "629"]), "concepto": lambda: r.choice(sorted(GASTOS)), "nombre": lambda: "Seguridad Social", "importe": lambda: r.choice([290.55, "290,55"]),
            "nif": lambda: cif("B", 21001), "retencion": lambda: 0, "clase": lambda: r.choice(["maquinaria", "ordenador", "venta", "cliente", "otro", "hacienda"]), "valor": lambda: r.choice([4000, "2"]),
            "factura": una, "factura_id": una, "porcentaje": lambda: 10, "afecto": lambda: 100, "escaso": lambda: False, "identificador": lambda: "1234 BCD", "todas": lambda: True, "id": lambda: r.randrange(1, 9),
            "apartado": lambda: r.choice(["1. Actividad de la empresa", "13. Otra información"]), "campo": lambda: r.choice(["plantilla", "epigrafe", "capital", "prorrata", "forma"]),
            "apuntes": lambda: [{"cuenta": "625", "debe": 10, "haber": 0}, {"cuenta": "480", "debe": 0, "haber": 10}], "datos": lambda: r.choice(facturas)["datos"], "movimiento_id": lambda: r.choice(movimientos),
            "facturas": lambda: [una()], "gasto": lambda: r.choice(["G45", "", "nomina", "impuestos"]), "no_deduce": lambda: True}
    with Pantalla(m) as p:
        for paso in range(pasos):
            h = r.choice(mcp.HERRAMIENTAS)
            propias, hace_falta = h["inputSchema"]["properties"], h["inputSchema"].get("required") or []
            args = {k: r.choice(e["enum"]) if "enum" in e else vale[k]() for k, e in propias.items() if k in hace_falta or r.random() < .7}
            args, hecho = estropea(args, r, r.choice([0, 0, 0, 0, 1, 1, 1, 2]))
            n = len(_fallos())
            sale = s._atender_sin_caer({"jsonrpc": "2.0", "id": paso, "method": "tools/call", "params": {"name": h["name"], "arguments": args}})
            if len(suyos := _fallos()) > n or sale.get("error", {}).get("code") == -32603:
                yield f"{h['name']} falla: {(suyos or ['?'])[-1]} · {hecho}"
                continue
            no = "error" in sale or sale["result"].get("isError")
            notas[f"agente: {'no vale' if no else 'contesta'}{'' if hecho else ', bien pedido'}"] += 1
            if no_es_un_numero(sale):
                yield f"{h['name']} da algo que no es un número · {hecho}"
            if no or not h["name"].startswith("proponer_"):
                continue
            for x in [x for x in p.pedir("propuestas")[1]["propuestas"] if x["estado"] == "pendiente"][:1]:
                codigo, dice = p.pedir("propuestas/aceptar", {"id": x["id"]})
                notas[f"agente: propuesta {'aceptada' if codigo == 200 else 'que no se puede aceptar'}"] += 1
                if codigo not in (200, 409):
                    yield f"aceptar lo de {h['name']} falla: {codigo} {(_fallos() or ['?'])[-1]} · {hecho}"
            if rotas := list(_se_abre(p, r)):
                yield f"tras {h['name']}: {'; '.join(rotas)} · {hecho}"
                return
        yield from _se_abre(p, r, 0)


def portal(m, notas, pasos=80):
    """Peticiones mal hechas al servidor del portal, que es el único que puede estar en Internet: contesta siempre, y lo que guarda queda donde debe."""
    from facturas.portal import Portal
    from facturas.portal_servidor import servidor

    r, d = random.Random(f"portal {m.semilla}"), _despacho(m)
    suyo = Portal(d.bandeja("cliente"))
    enlace = suyo.enlace_nuevo("http://127.0.0.1:8350").rsplit("/", 1)[1]
    pedida = suyo.pedir("El extracto de marzo", "persona")
    raiz = m.carpeta.parent
    habia, n = {f for f in raiz.rglob("*") if f.is_file()}, len(_fallos())
    s = servidor(d, 0)
    threading.Thread(target=s.serve_forever, daemon=True).start()

    def manda(crudo):
        with socket.create_connection(("127.0.0.1", s.server_port), timeout=20) as c:
            try:
                c.sendall(crudo)
                c.shutdown(socket.SHUT_WR)
            except OSError:  # ha contestado y colgado antes de leerlo todo
                pass
            sale = b""
            try:
                while x := c.recv(1 << 16):
                    sale += x
            except ConnectionResetError:
                pass
        return sale

    def cualquiera():
        return r.choice([x for x in BASURA if isinstance(x, str)])
    try:
        for _ in range(pasos):
            ruta = r.choice([f"/p/{enlace}/subir"] * 5 + [f"/p/{enlace}/responder"] * 4 + [f"/p/{enlace}", f"/p/{enlace}/datos", f"/p/{enlace}/logo", "/portal.js", f"/p/{enlace}/../../datos", f"/p/{'x' * 43}/subir",
                             "/", "//", "/p/", f"/p/{enlace}%00/datos", f"/p/{enlace}/datos?x=1", "/" + "a" * r.choice([10, 70_000]), "*", f"http://otro.es/p/{enlace}/datos"])
            metodo = r.choice(["POST"] * 4 + ["GET"]) if r.random() < .9 else r.choice(["HEAD", "PUT", "DELETE", "OPTIONS", "post", "X" * 200, ""])
            nombre = r.choice(["factura.pdf", "extracto.csv", "foto.jpg", "a.xml", "../../fuera.pdf", "..\\fuera.pdf", ".pdf", "a.exe", "x" * 300 + ".pdf", "CON.pdf", "a\x00b.pdf", cualquiera() + ".pdf", cualquiera()])
            cuerpo = r.choice([b"%PDF-1.4\n%prueba\n", b"Fecha;Concepto;Importe\n01/02/2026;x;1,00\n", b"\xff\xd8\xff\xe0" + b"0" * 60, b"<Facturae/>", b"", b"MZ", *RAROS, bytes(r.randrange(256) for _ in range(300))])
            if ruta.endswith("responder"):
                x, _que = estropea({"id": pedida, "texto": "Mandado"}, r, r.choice([0, 1, 2]))
                cuerpo = r.choice([json.dumps(x).encode()] * 6 + [cuerpo, b"[" * 50_000, b"[]", b"3", b'{"id": 1' + b"0" * 5000 + b"}"])
            largo = r.choice([str(len(cuerpo))] * 9 + ["", "-1", "abc", "5e3", "9" * 30, str(len(cuerpo) + 50), "3", "٣", "+5", "20000001"])
            cabeceras = [("Host", "x"), ("X-Portal", r.choice(["1"] * 9 + ["", "2"])), ("X-Nombre", r.choice([quote(nombre, errors="replace")] * 6 + [nombre.replace("\x00", "").replace("\n", "")])), ("Content-Length", largo),
                         *([("X-Peticion", r.choice([str(pedida)] * 4 + ["abc", "-1", "9" * 30, "1.5", "٣"]))] if r.random() < .4 else []), *([("Transfer-Encoding", "chunked")] if r.random() < .05 else []),
                         *([(f"X-{i}", "y") for i in range(150)] if r.random() < .03 else []), *([("Expect", "100-continue")] if r.random() < .05 else [])]
            peticion = f"{metodo} {ruta} HTTP/1.1\r\n".encode() + b"".join(f"{k}: {v}\r\n".encode("utf-8", "replace") for k, v in cabeceras) + b"Connection: close\r\n\r\n" + cuerpo
            sale = manda(peticion if r.random() < .97 else peticion[: r.randrange(len(peticion))])
            codigos = re.findall(rb"^HTTP/1\.[01] (\d{3})", sale) or [b"nada"]
            notas[f"portal: {codigos[-1].decode()}"] += 1
            if codigos[-1] == b"500" or len(suyos := _fallos()) > n:
                n = len(_fallos())
                yield f"{metodo} {ruta[:60].replace(enlace, '…')} falla: {(suyos or ['?'])[-1]} · {cabeceras[1:5]}"
        if b" 200 " not in manda(f"GET /p/{enlace}/datos HTTP/1.1\r\nHost: x\r\nConnection: close\r\n\r\n".encode()).splitlines()[0]:
            yield f"la página del cliente ya no se abre: {(_fallos() or ['?'])[-1]}"
    finally:
        s.shutdown(), s.server_close()
    for f in {f for f in raiz.rglob("*") if f.is_file()} - habia:
        de = f.relative_to(raiz)
        if not (f.parent in (m.b.carpeta, m.b.carpeta / "Del cliente") and re.fullmatch(r"portal-\d{8}-\d{6}-[A-Za-z0-9._ -]{1,90}", f.name)) and ".facturas" not in de.parts and de.parts[0] != "despacho":
            yield f"ha guardado {de}"
    with Pantalla(m) as p:
        yield from _se_abre(p, r, 0)


def _estropea_el_libro(crudo, r):
    """Un libro con celdas, renglones y columnas cambiados por cualquier cosa; o el fichero, a trozos."""
    import openpyxl
    from openpyxl.utils.exceptions import IllegalCharacterError

    if r.random() < .12:
        i = r.randrange(len(crudo))
        return crudo[:i] + r.choice(RAROS) + crudo[i + r.randrange(200):]
    libro = openpyxl.load_workbook(BytesIO(crudo))
    for _ in range(r.choice([1, 2, 4, 9])):
        h = r.choice(libro.worksheets)
        fila, columna = r.randrange(1, h.max_row + 2), r.randrange(1, h.max_column + 1)
        que = r.random()
        try:
            if que < .07 and h.max_row > 1:
                h.delete_rows(fila, r.randrange(1, 3))
            elif que < .12 and h.max_column > 1:
                h.delete_cols(columna)
            elif que < .17:
                h.insert_rows(fila)
            elif que < .22:
                h.insert_cols(columna)
            elif que < .25 and len(libro.worksheets) > 1:
                libro.remove(h)
            elif que < .4 and h.max_row > 2:  # la celda de otra
                h.cell(fila, columna).value = h.cell(r.randrange(1, h.max_row + 1), r.randrange(1, h.max_column + 1)).value
            else:
                v = r.choice([x for x in BASURA if isinstance(x, (str, int, float, bool, type(None)))])
                h.cell(fila, columna).value = v if not isinstance(v, int) or abs(v) < 10**300 else str(v)
        except (ValueError, AttributeError, IllegalCharacterError):  # lo que un Excel no admite, o una celda juntada con otra
            continue
    try:
        libro.save(sale := BytesIO())
    except AttributeError:  # una celda que quedó con la clase de la que había
        return crudo
    return sale.getvalue()


def _estropea_el_texto(crudo, r):
    for _ in range(r.choice([1, 3, 10])):
        i = r.randrange(len(crudo) or 1)
        crudo = crudo[:i] + r.choice([*RAROS, b"5", b"7", b"-", b"T", b"0"]) + crudo[i + r.choice([0, 1, 1, 1, 30]):]
    return crudo


def libros(m, notas):
    """Los libros y las declaraciones de este negocio, estropeados, dejados en una carpeta vacía y traídos; y un extracto y un balance, igual."""
    from facturas import cuentas
    from facturas.bandeja import Bandeja

    r = random.Random(f"libros {m.semilla}")
    suyos = [(f.name, f.read_bytes()) for t in (r.randrange(1, 5), 4) for f in cuentas.ficheros(m.b, AÑO, t)[1] if f.suffix in (".xlsx", ".txt")]
    for vez in range(3):
        (carpeta := m.carpeta.parent / f"de otro {vez}").mkdir()
        b = Bandeja(carpeta)
        b.negocio = m.b.negocio
        if r.random() < .4:  # con algo escrito antes
            b.guardar_hoja(AÑO, b.hoja(AÑO) | {k: v for k, v in m.b.hoja(AÑO).items() if k in ("datos", "ingresos", "modulos")})
        otro = Mundo.__new__(Mundo)
        otro.b, otro.r, otro.carpeta, otro.semilla = b, r, carpeta, m.semilla
        with Pantalla(otro) as p:
            def deja(ruta, nombre, crudo):
                import http.client

                c = http.client.HTTPConnection("127.0.0.1", p.servidor.server_port, timeout=60)
                c.request("POST", f"/api/{ruta}", crudo, {"X-Facturas": "1", "X-Nombre": quote(nombre)})
                x = c.getresponse()
                x.read(), c.close()
                return x.status
            dejados = []
            for nombre, crudo in r.sample(suyos, min(len(suyos), r.choice([1, 2, 4]))):
                if r.random() < .8:
                    crudo = _estropea_el_libro(crudo, r) if nombre.endswith(".xlsx") else _estropea_el_texto(crudo, r)
                codigo = deja("venir/fichero", nombre, crudo)
                dejados.append(nombre)
                notas[f"libros: al dejarlo, {codigo}"] += 1
                if codigo not in (200, 409):
                    yield f"dejar {nombre} falla: {codigo} {(_fallos() or ['?'])[-1]}"
            codigo, dice = p.pedir("venir")
            if codigo != 200 or no_es_un_numero(dice):
                yield f"con {dejados}, no se ve lo que traen: {codigo} {(_fallos() or ['?'])[-1]}"
                continue
            for x in dice["ficheros"]:
                if x.get("pregunta") and r.random() < .8:
                    p.pedir("venir/decir", {"id": x["id"], "de": r.choice(["ingresos", "gastos", "x"])})
            codigo, dice = p.pedir("venir/traer", {"sustituir": r.random() < .5})
            notas[f"libros: al traerlos, {codigo}"] += 1
            if codigo not in (200, 409):
                yield f"traer {dejados} falla: {codigo} {(_fallos() or ['?'])[-1]}"
            linea = lambda: ";".join(str(r.choice(["01/02/2026", "Recibo Luz", "-12,50", "100,00", *(x for x in BASURA if isinstance(x, str))])).replace("\n", " ") for _ in range(4))
            extracto = ("Fecha;Concepto;Importe;Saldo\n02/02/2026;Recibo Luz;-12,50;100,00\n" + "\n".join(linea() for _ in range(5))).encode("utf-8", "replace")
            balance = ("Cuenta;Nombre;Debe;Haber;Saldo\n5720000;Bancos;100,00;0,00;100,00\n" + "\n".join(linea() for _ in range(5))).encode("utf-8", "replace")
            for ruta, nombre, crudo in (("banco/extracto?misma=si", "extracto.csv", extracto), (f"contabilidad/{AÑO}/saldos", "balance.csv", balance)):
                codigo = deja(ruta, nombre, crudo)
                notas[f"{nombre}: {codigo}"] += 1
                if codigo not in (200, 409):
                    yield f"{nombre} falla: {codigo} {(_fallos() or ['?'])[-1]} · {ascii(crudo.decode())[-300:]}"
            if rotas := list(_se_abre(p, r, 0)):
                yield f"tras traer {dejados}: {'; '.join(rotas[:3])}"


def electronicas(m, notas):
    """Facturas electrónicas estropeadas en la carpeta: se leen o van a revisión, y todo se abre."""
    from facturas.bandeja import Bandeja

    from .emitir import RAIZ, Emite

    r = random.Random(f"electronicas {m.semilla}")
    (de := m.carpeta.parent / "emite").mkdir()
    ejemplos = [crudo for xs in Emite(m.semilla, de).electronicas.values() for _, crudo, _ in xs] + [(RAIZ / "docs/spfe/ejemplos/factura.xml").read_bytes()]
    ejemplos += [re.search(r'^CAFE = """(.*?)"""', (RAIZ / "tests/test_electronica.py").read_text(), re.S | re.M)[1].encode()] * 3  # una CII
    (carpeta := m.carpeta.parent / "de xml").mkdir()
    for i in range(12):
        x = r.choice(ejemplos)
        for _ in range(r.choice([1, 1, 2, 4])):
            trozos = list(re.finditer(rb">([^<>]{1,200})<", x))
            if trozos and r.random() < .8:
                t, v = r.choice(trozos), str(r.choice(BASURA)).replace("&", "&amp;").replace("<", "&lt;").encode("utf-8", "replace")
                x = x[: t.start(1)] + v + x[t.end(1):]
            else:
                x = _estropea_el_texto(x, r)
        (carpeta / f"factura {i}.xml").write_bytes(x)
    b = Bandeja(carpeta)
    b.negocio = m.b.negocio
    b.meter_electronicas()
    otro = Mundo.__new__(Mundo)
    otro.b, otro.r, otro.carpeta, otro.semilla = b, r, carpeta, m.semilla
    todas = b.todas()
    notas["electrónicas"] += len(todas)
    with Pantalla(otro) as p:
        for x in todas:
            codigo, _ = p.pedir("aprobar", {"id": x["id"], "datos": x["datos"], "con_avisos": True})
            notas[f"electrónicas: al aprobar, {codigo}"] += 1
            if codigo not in (200, 400, 409):
                yield f"aprobar falla: {codigo} {(_fallos() or ['?'])[-1]} · {ascii(x['datos'])[:300]}"
        yield from _se_abre(p, r, 0)


TODO = {"agente": agente, "portal": portal, "libros": libros, "electronicas": electronicas}


def revisar(semilla, carpeta, solo=(), clase=None):
    m, mal, notas = Mundo(semilla, carpeta / "carpeta", clase=clase), [], Counter()
    m.crear()
    m.declara()
    for nombre, comprobar in TODO.items():
        if solo and nombre not in solo:
            continue
        try:
            mal += [(nombre, texto) for texto in comprobar(m, notas)]
        except Exception as e:
            mal.append((nombre, fallo(e)))
    return m.clase, mal, notas
