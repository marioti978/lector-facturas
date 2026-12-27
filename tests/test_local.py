"""Lectura con un modelo local (Ollama), con un servidor falso en 127.0.0.1: nada sale del ordenador ni cuesta."""

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from facturas import leer as local

D = {
    "emisor": "Ejemplo SL",
    "nif_emisor": "B12345674",
    "numero_factura": "1",
    "fecha": "2026-01-01",
    "iva": [{"tipo": 21, "base": "100,00", "cuota": "21,00"}],
    "recargo": "",
    "retencion": "",
    "total": "121,00",
}


@pytest.fixture
def ollama(monkeypatch):
    """Ollama falso: `estado` dice qué modelos tiene, si ve imágenes y qué contesta; `pedido` guarda lo que le llega."""
    estado = {
        "modelos": {"m": ["completion", "vision"]},
        "respuesta": json.dumps(D),
        "pedido": [],
    }

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            cuerpo = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            estado["pedido"].append((self.path, cuerpo))
            if self.path == "/api/show":
                if cuerpo["model"] not in estado["modelos"]:
                    return self.send_error(404)
                r = {"capabilities": estado["modelos"][cuerpo["model"]]}
            else:
                r = {"message": {"content": estado["respuesta"]}}
            b = json.dumps(r).encode()
            (
                self.send_response(200),
                self.send_header("Content-Length", str(len(b))),
                self.end_headers(),
            )
            self.wfile.write(b)

    s = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=s.serve_forever, daemon=True).start()
    monkeypatch.setattr(local, "URL", f"http://127.0.0.1:{s.server_address[1]}/api")
    yield estado
    s.shutdown()


def test_preparar(ollama, monkeypatch):
    assert local.preparar("m") is True
    ollama["modelos"]["ciego"] = ["completion"]
    assert local.preparar("ciego") is False
    with pytest.raises(ValueError, match="ollama pull otro"):
        local.preparar("otro")
    monkeypatch.setattr(local, "URL", "http://127.0.0.1:9/api")
    with pytest.raises(ValueError, match="ollama serve"):
        local.preparar("m")


def test_lecturas_que_hacen_falta(ollama, tmp_path):
    from facturas.ejemplo import pdf

    f = tmp_path / "a.pdf"
    f.write_bytes(pdf([(50, 700, 12, "Factura 1")]))
    bien = "Factura 1 Ejemplo SL NIF B12345674 1 de enero de 2026 Base 100,00 IVA 21 % 21,00 Total 121,00"
    r = local.leer_factura(f, bien, "texto", "m", ve=True)
    assert (
        r["leido"]["total"] == 121
        and not r["visto"]
        and r["coste"] == 0
        and len(ollama["pedido"]) == 1
    )
    r = local.leer_factura(
        f, "otra cosa", "texto", "m", ve=True
    )  # no cuadra con el texto: se relee viendo la página
    assert (
        r["visto"]
        and "images" in ollama["pedido"][-1][1]["messages"][0]
        and len(ollama["pedido"]) == 3
    )
    assert (
        not local.leer_factura(f, "otra cosa", "texto", "m", ve=False)["visto"]
        and len(ollama["pedido"]) == 4
    )
    r = local.leer_factura(f, "texto del OCR", "escaneo", "m", ve=True)  # dos lecturas: solo de la imagen retocada, y con el OCR
    contraste, lectura = (x[1]["messages"][0] for x in ollama["pedido"][-2:])
    assert r["visto"] and r["contraste"]["total"] == 121 and "images" in contraste and "images" in lectura
    assert "texto del OCR" in lectura["content"] and "texto del OCR" not in contraste["content"]
    r = local.leer_factura(f, "texto del OCR", "escaneo", "m", ve=False)  # sin ver la imagen, nada que contrastar
    assert not r["visto"] and r["contraste"] is None and "images" not in ollama["pedido"][-1][1]["messages"][0]


def test_leer_carpeta(ollama, monkeypatch, tmp_path, capsys):
    from facturas.__main__ import main
    from facturas.bandeja import Bandeja
    from facturas.ejemplo import pdf

    (tmp_path / "a.pdf").write_bytes(
        pdf(
            [
                (
                    50,
                    700,
                    12,
                    "Factura 1 de Ejemplo SL, NIF B12345674, 1 de enero de 2026",
                ),
                (
                    50,
                    650,
                    12,
                    "Reparto de género durante todo el mes de enero, según albaranes",
                ),
                (50, 600, 12, "Base 100,00 IVA 21 % 21,00 Total 121,00"),
            ]
        )
    )
    monkeypatch.setitem(
        sys.modules, "anthropic", None
    )  # sin la biblioteca de la API: no hace falta
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "facturas",
            "leer",
            str(tmp_path),
            "--local",
            "m",
            "--nombre",
            "Bar",
            "--nif",
            "00000001R",
        ],
    )
    main()
    salida = capsys.readouterr().out
    assert "sin coste" in salida and "Leídas 1" in salida
    estados = {x["fichero"]: x["estado"] for x in Bandeja(tmp_path).todas()}
    assert estados == {"a.pdf": "sola"}
    assert all(p == "/api/show" or p == "/api/chat" for p, _ in ollama["pedido"])


def test_una_mala_no_para_las_demas_y_sin_ollama_para(
    ollama, monkeypatch, tmp_path, capsys
):
    from facturas.__main__ import main
    from facturas.bandeja import Bandeja
    from facturas.ejemplo import pdf

    for n in "ab":
        (tmp_path / f"{n}.pdf").write_bytes(
            pdf([(50, 700, 12, f"Factura {n} de Ejemplo SL " * 3)])
        )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "facturas",
            "leer",
            str(tmp_path),
            "--local",
            "m",
            "--nombre",
            "Bar",
            "--nif",
            "00000001R",
        ],
    )
    ollama["respuesta"] = "{no es json"
    main()
    assert "a.pdf: JSONDecodeError" in capsys.readouterr().out
    assert {x["estado"] for x in Bandeja(tmp_path).todas()} == {
        "revisar"
    }  # sin lectura: las ve una persona
    (tmp_path / "c.pdf").write_bytes(
        pdf([(50, 700, 12, "Factura c de Ejemplo SL " * 3)])
    )
    monkeypatch.setattr(local, "URL", "http://127.0.0.1:9/api")
    with pytest.raises(SystemExit, match="ollama serve"):
        main()


def test_hace_falta_tope_o_local(monkeypatch, tmp_path):
    from facturas.__main__ import main

    monkeypatch.setattr(sys, "argv", ["facturas", "leer", str(tmp_path)])
    with pytest.raises(SystemExit, match="--local"):
        main()
    monkeypatch.setattr(
        sys, "argv", ["facturas", "leer", str(tmp_path), "--tope", "1", "--local"]
    )
    with pytest.raises(SystemExit):
        main()
