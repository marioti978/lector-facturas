"""Lee una factura con la API de Claude. A diferencia de `leer`, la factura sale del equipo."""
import base64
import json
import tempfile
from pathlib import Path

import anthropic

from .comprobar import motivos
from .cuadrar import arreglar
from .leer import ESQUEMA, INSTRUCCIONES, normalizar
from .texto import IMAGEN, imagenes, recortar, tipo as tipo_de_fichero

# Dólares por millón de tokens (entrada, salida); noviembre de 2026
PRECIOS = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.00, 10.00)}


def _cerrado(e):
    """La API exige que el esquema no admita campos de más."""
    if isinstance(e, dict):
        e = {k: _cerrado(v) for k, v in e.items()}
        return {**e, "additionalProperties": False} if e.get("type") == "object" else e
    return [_cerrado(x) for x in e] if isinstance(e, list) else e


def _adjunto(tipo, formato, fichero):
    crudo = Path(fichero).read_bytes()
    if tipo == "document":
        crudo = crudo[crudo.index(b"%PDF"):]  # algunos traen basura delante y la API los rechaza
    datos = base64.standard_b64encode(crudo).decode()
    return {"type": tipo, "source": {"type": "base64", "media_type": formato, "data": datos}}


def leer(texto, modelo, pdf=None, cliente="", realzar=False, api=None):
    """(datos, coste en dólares). Datos es None si no hubo lectura completa: esa factura va a revisión.

    Sin `texto`, lee solo lo que ve en `pdf`; con `realzar`, de una imagen retocada en vez del original, para que
    una segunda lectura no repita sin más la primera."""
    api = api or anthropic.Anthropic()
    aviso = f"El cliente es {cliente}: nunca es el emisor.\n" if cliente else ""
    cuerpo = f"<factura>\n{recortar(texto)}\n</factura>" if texto else "La factura es el documento adjunto."
    partes = [{"type": "text", "text": f"{INSTRUCCIONES}\n{aviso}{cuerpo}"}]
    if pdf:
        if tipo_de_fichero(pdf) == "pdf" and not realzar:
            partes.insert(0, _adjunto("document", "application/pdf", pdf))
        else:
            with tempfile.TemporaryDirectory() as c:
                partes[:0] = [_adjunto("image", IMAGEN[i.suffix], i) for i in imagenes(pdf, c, 2000, realzar=realzar)]
    r = api.messages.create(
        model=modelo, max_tokens=8000, messages=[{"role": "user", "content": partes}],
        output_config={"effort": "low", "format": {"type": "json_schema", "schema": _cerrado(ESQUEMA)}},
    )
    entrada, salida = PRECIOS[modelo]
    coste = (r.usage.input_tokens * entrada + r.usage.output_tokens * salida) / 1e6
    if r.stop_reason != "end_turn":
        return None, coste
    return normalizar(json.loads(next(b.text for b in r.content if b.type == "text"))), coste


# Lo que puede fallar en la segunda lectura de una factura sin que sea cosa de todas (un PDF que la API no acepta, una respuesta rota)
SOLO_ESTA = (anthropic.BadRequestError, ValueError, KeyError)


def leer_factura(f, texto, origen, modelo, cliente="", nif_propio="", api=None):
    """Todas las lecturas que hacen falta: {leido, contraste, visto, coste}.

    Si la segunda lectura falla, vale la primera, que ya está cobrada: antes se perdía con su coste, que no contaba para el tope (con
    cuarenta facturas así se gastaba varias veces lo dicho sin que ninguna quedara leída)."""
    if origen == "escaneo":  # se manda entero, dos veces
        leido, coste = leer("", modelo, f, cliente, api=api)
        try:
            contraste, otro = leer("", modelo, f, cliente, realzar=True, api=api)
        except SOLO_ESTA:
            contraste, otro = None, 0  # sin contraste, la mira una persona
        return {"leido": leido, "contraste": contraste, "visto": True, "coste": coste + otro}
    # si el PDF lleva texto, basta con él; si algo no cuadra, se relee viendo la página
    leido, coste = leer(texto, modelo, cliente=cliente, api=api)
    visto = not leido or bool(motivos(arreglar(leido, texto, nif_propio), texto, nif_propio, propio=cliente))
    if visto:
        try:
            leido, otro = leer(texto, modelo, f, cliente, api=api)
            coste += otro
        except SOLO_ESTA:
            visto = False  # se queda con lo leído del texto, sin haber visto la página
    return {"leido": leido, "contraste": None, "visto": visto, "coste": coste}
