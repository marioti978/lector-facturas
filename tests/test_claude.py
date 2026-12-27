import json
from types import SimpleNamespace as N

import pytest

pytest.importorskip("anthropic")
from facturas.leer_claude import _cerrado, leer
from facturas.leer import ESQUEMA

D = {"emisor": "E", "nif_emisor": "B12345674", "numero_factura": "1", "fecha": "2026-01-01",
     "iva": [{"tipo": 21, "base": "100,00", "cuota": "21,00"}], "recargo": "", "retencion": "", "total": "121,00"}


def falsa(parada):
    r = N(stop_reason=parada, usage=N(input_tokens=1_000_000, output_tokens=0), content=[N(type="text", text=json.dumps(D))])
    return N(messages=N(create=lambda **k: r))


def test_lee_y_cuenta_el_coste():
    d, coste = leer("x", "claude-haiku-5-5", api=falsa("end_turn"))
    assert d["total"] == 121 and d["iva"][0]["base"] == 100 and coste == pytest.approx(0.10)


def test_a_medias_o_rechazada_va_a_revision():
    assert leer("x", "claude-haiku-5-5", api=falsa("refusal"))[0] is None
    assert leer("x", "claude-haiku-5-5", api=falsa("max_tokens"))[0] is None


def test_esquema_cerrado():
    e = _cerrado(ESQUEMA)
    assert e["additionalProperties"] is False and e["properties"]["iva"]["items"]["additionalProperties"] is False


def test_lecturas_que_hacen_falta(monkeypatch, tmp_path):
    from facturas import leer_claude
    veces = []
    monkeypatch.setattr(leer_claude, "leer", lambda texto, modelo, pdf=None, cliente="", realzar=False, api=None:
                        (veces.append((bool(texto), bool(pdf), realzar)), (leer_claude.normalizar(json.loads(json.dumps(D))), 1))[1])
    r = leer_claude.leer_factura("f", "", "escaneo", "m")
    assert r["coste"] == 2 and r["contraste"] and veces == [(False, True, False), (False, True, True)]
    veces.clear()
    bien = "Factura 1 de 01/01/2026 B12345674 100,00 21,00 121,00"
    assert not leer_claude.leer_factura("f", bien, "texto", "m")["visto"] and len(veces) == 1
    assert leer_claude.leer_factura("f", "otra cosa", "texto", "m")["visto"] and len(veces) == 3
    assert leer_claude.leer_factura("f", bien.replace("01/01", "10/01"), "texto", "m")["visto"] and len(veces) == 5  # la fecha no es la que pone: mira la página


def test_leer_carpeta(monkeypatch, tmp_path, capsys):
    import sys
    import anthropic
    from facturas.bandeja import Bandeja
    from facturas.ejemplo import pdf
    (tmp_path / "a.pdf").write_bytes(pdf([(50, 700, 12, "Factura 1 de Ejemplo SL, NIF B12345674, 1 de enero de 2026"), (50, 650, 12, "Reparto de género durante todo el mes de enero, según albaranes"), (50, 600, 12, "Base 100,00 IVA 21 % 21,00 Total 121,00")]))
    (tmp_path / "b.pdf").write_text("<!doctype html>")
    (tmp_path / "c.pdf").write_bytes(pdf([(50, 700, 12, "x " * 60)]))
    monkeypatch.setattr(anthropic, "Anthropic", lambda: falsa("end_turn"))
    monkeypatch.setattr(sys, "argv", ["facturas", "leer", str(tmp_path), "--tope", "0.05", "--nombre", "Bar", "--nif", "00000001R"])
    from facturas.__main__ import main
    main()
    assert {x["fichero"]: x["estado"] for x in Bandeja(tmp_path).todas()} == {"a.pdf": "sola"}  # la primera ya pasa del tope
    main()
    assert {x["fichero"]: x["estado"] for x in Bandeja(tmp_path).todas()} == {"a.pdf": "revisar", "b.pdf": "revisar", "c.pdf": "revisar"}  # «c» dice lo mismo que «a»
