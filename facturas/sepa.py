"""Remesas de adeudos directos SEPA (esquema básico, CORE) en el formato pain.008.001.02 de la norma ISO 20022, el que piden los bancos
españoles para el cuaderno 19.14 en XML. Esquema en `docs/sepa/pain.008.001.02.xsd`.

- Identificador del acreedor (AT-02 del EPC): «ES», dos dígitos de control, el sufijo de tres caracteres (normalmente «000», el que dé
  el banco) y el NIF. Los dígitos se calculan con el NIF y «ES00» (letras a números, módulo 97), sin el sufijo.
- Un bloque de pago (PmtInf) por tipo de secuencia: FRST el primer adeudo de un mandato y RCUR los siguientes.
- Los textos, en el juego de caracteres latino básico de SEPA (sin tildes ni eñes)."""

import re
import unicodedata
from xml.etree import ElementTree as ET

from .importes import solo_codigo_nif

NS = "urn:iso:std:iso:20022:tech:xsd:pain.008.001.02"


def texto(s, largo):
    """Solo letras, cifras y los signos que admite SEPA, sin tildes; cortado a `largo`."""
    s = unicodedata.normalize("NFD", str(s or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9/\-?:().,'+ ]", " ", s).strip()[:largo] or "-"


def identificador_acreedor(nif, sufijo="000", pais="ES"):
    """AT-02: ES + control + sufijo + NIF (de aquí, sin el «ES» del NIF-IVA si se ha escrito con él: el país ya va delante)."""
    nif = solo_codigo_nif(nif) if pais == "ES" else re.sub(r"[^A-Z0-9]", "", nif.upper())
    numeros = "".join(str(int(c, 36)) for c in nif + pais + "00")
    return f"{pais}{98 - int(numeros) % 97:02d}{sufijo}{nif}"


def _e(padre, etiqueta, valor=None, **atrib):
    x = ET.SubElement(padre, f"{{{NS}}}{etiqueta}", atrib)
    if valor is not None:
        x.text = str(valor)
    return x


def _agente(padre, etiqueta, bic):
    a = _e(_e(padre, etiqueta), "FinInstnId")
    if bic:
        _e(a, "BIC", bic)
    else:  # dentro de SEPA no hace falta: «NOTPROVIDED»
        _e(_e(a, "Othr"), "Id", "NOTPROVIDED")


def remesa(acreedor, fecha_cargo, adeudos, ident, creada):
    """Bytes del fichero. `acreedor`: {nombre, nif, iban, bic, sufijo}; `adeudos`: [{id (de la factura), importe, nombre, iban, bic,
    mandato, fecha_mandato, secuencia (FRST o RCUR), concepto}]; `ident`: identificador único de la remesa; `creada`: fecha y hora ISO."""
    if not adeudos:
        raise ValueError("una remesa sin adeudos")
    id_acreedor = identificador_acreedor(
        acreedor["nif"], acreedor.get("sufijo") or "000"
    )
    raiz = ET.Element(f"{{{NS}}}Document")
    d = _e(raiz, "CstmrDrctDbtInitn")
    g = _e(d, "GrpHdr")
    _e(g, "MsgId", texto(ident, 35)), _e(g, "CreDtTm", creada[:19])
    (
        _e(g, "NbOfTxs", len(adeudos)),
        _e(g, "CtrlSum", f"{sum(a['importe'] for a in adeudos):.2f}"),
    )
    i = _e(g, "InitgPty")
    _e(i, "Nm", texto(acreedor["nombre"], 70))
    _e(_e(_e(_e(i, "Id"), "OrgId"), "Othr"), "Id", id_acreedor)
    for secuencia in ("FRST", "RCUR"):
        suyos = [a for a in adeudos if a["secuencia"] == secuencia]
        if not suyos:
            continue
        p = _e(d, "PmtInf")
        _e(p, "PmtInfId", texto(f"{ident}-{secuencia}", 35)), _e(p, "PmtMtd", "DD")
        (
            _e(p, "NbOfTxs", len(suyos)),
            _e(p, "CtrlSum", f"{sum(a['importe'] for a in suyos):.2f}"),
        )
        t = _e(p, "PmtTpInf")
        (
            _e(_e(t, "SvcLvl"), "Cd", "SEPA"),
            _e(_e(t, "LclInstrm"), "Cd", "CORE"),
            _e(t, "SeqTp", secuencia),
        )
        _e(p, "ReqdColltnDt", fecha_cargo)
        _e(_e(p, "Cdtr"), "Nm", texto(acreedor["nombre"], 70))
        _e(_e(_e(p, "CdtrAcct"), "Id"), "IBAN", acreedor["iban"])
        _agente(p, "CdtrAgt", acreedor.get("bic"))
        _e(p, "ChrgBr", "SLEV")
        o = _e(_e(_e(_e(p, "CdtrSchmeId"), "Id"), "PrvtId"), "Othr")
        _e(o, "Id", id_acreedor), _e(_e(o, "SchmeNm"), "Prtry", "SEPA")
        for a in suyos:
            if texto(a["mandato"], 35) != a["mandato"]:  # la del mandato firmado, tal cual: cambiada o cortada, el banco no la casa con él
                raise ValueError(f"la referencia del mandato «{a['mandato']}» no se puede escribir tal cual en una remesa SEPA")
            x = _e(p, "DrctDbtTxInf")
            _e(_e(x, "PmtId"), "EndToEndId", texto(a["id"], 35))
            _e(x, "InstdAmt", f"{a['importe']:.2f}", Ccy="EUR")
            m = _e(_e(x, "DrctDbtTx"), "MndtRltdInf")
            (
                _e(m, "MndtId", texto(a["mandato"], 35)),
                _e(m, "DtOfSgntr", a["fecha_mandato"]),
            )
            _agente(x, "DbtrAgt", a.get("bic"))
            _e(_e(x, "Dbtr"), "Nm", texto(a["nombre"], 70))
            _e(_e(_e(x, "DbtrAcct"), "Id"), "IBAN", a["iban"])
            _e(_e(x, "RmtInf"), "Ustrd", texto(a["concepto"], 140))
    ET.register_namespace("", NS)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
        raiz, encoding="utf-8"
    )
