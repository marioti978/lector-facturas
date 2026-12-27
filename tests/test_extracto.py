"""Los extractos de los bancos de Internet y los formatos que no son una tabla con «Fecha; Concepto; Importe». Todo inventado."""
import io
import re
import zipfile
from datetime import date

import openpyxl
import pytest

from facturas.banco import Banco
from facturas.extracto import NoSeEntiende, excel, leer
from test_pantalla import b  # noqa: F401 (fixture)


def movs(texto, codigo="utf-8", cuenta=0):
    c = leer(texto.encode(codigo) if isinstance(texto, str) else texto)[cuenta]
    return [(m["fecha"], m["texto"], m["importe"], *([m["saldo"]] if "saldo" in m else [])) for m in c["movimientos"]]


def test_un_excel_ocupa_lo_que_ocupa():
    """Una celda perdida en la última esquina (17.000 millones de celdas) dejaba el ordenador sin memoria, y de la hoja que dice que solo ocupa «A1», como
    la escriben algunos programas, no se leía nada más."""
    libro = openpyxl.Workbook()
    for fila in (["Fecha", "Concepto", "Importe", "Saldo"], ["03/02/2026", "Recibo Luz", -12.5, 100], [], ["04/02/2026", "Abono", 20, 120]):
        libro.active.append(fila)
    lejos = {"nada": None, "A1048576": " ", "XFD1": " ", "XFD1048576": "x"}
    for celda, v in lejos.items():
        if v:
            libro.active[celda] = v
        libro.save(sale := io.BytesIO())
        (_, filas), = excel(sale.getvalue())
        assert len(filas) == 4 and {len(x) for x in filas} == {4}, celda
        assert movs(sale.getvalue()) == [("2026-02-03", "Recibo Luz", -12.5, 100), ("2026-02-04", "Abono", 20, 120)], celda
    with zipfile.ZipFile(sale) as z, zipfile.ZipFile(corto := io.BytesIO(), "w") as w:
        for n in z.namelist():
            w.writestr(n, re.sub(rb'<dimension ref="[^"]+"', b'<dimension ref="A1"', z.read(n)))
    assert excel(corto.getvalue())[0][1] == filas


@pytest.mark.parametrize("fin", ["\n", "\r\n", "\r"])  # el último, el de un Excel de Mac: Python no lo admite
def test_unas_comillas_sin_cerrar_no_se_tragan_lo_de_debajo(fin):
    """Un concepto cortado a los treinta caracteres se queda con las comillas abiertas: los movimientos de debajo entraban en esa casilla y no salían, sin
    que se dijera nada. Una casilla con varios renglones, en cambio, es una casilla."""
    filas = ["Fecha;Concepto;Importe", '03/02/2026;"La Gaviota de los mares;-12,50', '04/02/2026;"Bar ""El Puerto""";-20,00', "05/02/2026;Abono;30,00"]
    assert [x[1:] for x in movs(fin.join(filas))] == [('"La Gaviota de los mares', -12.5), ('Bar "El Puerto"', -20), ("Abono", 30)]
    filas[1] = f'03/02/2026;"Recibo{fin}Luz";-12,50'
    assert [x[1:] for x in movs(fin.join(filas))] == [("Recibo Luz", -12.5), ('Bar "El Puerto"', -20), ("Abono", 30)]
    filas[1] = '03/02/2026;"' + "largo " * 40_000 + ";-12,50"  # una casilla con más letras de las que admite Python de serie
    assert [x[2] for x in movs(fin.join(filas))] == [-12.5, -20, 30]


def test_n26():
    nuevo = ('"Booking Date","Value Date","Partner Name","Partner Iban",Type,"Payment Reference","Account Name","Amount (EUR)","Original Amount","Original Currency","Exchange Rate"\n'
             '2026-02-03,2026-02-03,"Panadería Inventada SL",ES9121000418450200051332,"Credit Transfer","Factura F-101","Main Account",-121.0,,,\n'
             '2026-02-04,2026-02-05,"SOFTWARE FICTICIO INC",,Presentment,,"Main Account",-9.25,10.0,USD,0.925\n')
    # lo comprado en dólares se cobró en euros: la columna de la moneda no es la del importe
    assert movs(nuevo) == [("2026-02-03", "Panadería Inventada SL | Factura F-101", -121), ("2026-02-04", "SOFTWARE FICTICIO INC", -9.25)]
    viejo = ('"Fecha","Beneficiario","Número de cuenta","Tipo de transacción","Referencia de pago","Cantidad (EUR)","Cantidad (Divisa extranjera)","Tipo de divisa extranjera","Tipo de cambio"\n'
             '"2026-02-03","Cliente Inventado","ES00","Ingreso","F2026-00001","242.0","","",""\n')
    assert movs(viejo) == [("2026-02-03", "Cliente Inventado | F2026-00001", 242)]


REVOLUT = """Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance
TOPUP,Current,2026-02-01 09:00:00,2026-02-01 09:00:01,Payment from Cliente Inventado,500.00,0.00,EUR,COMPLETED,500.00
TRANSFER,Current,2026-02-02 10:00:00,2026-02-02 10:00:02,To Taller Ficticio SL,-121.00,0.50,EUR,COMPLETED,378.50
CARD_PAYMENT,Current,2026-02-02 11:00:00,2026-02-03 08:10:00,Papelería Inventada,-20.00,0.00,EUR,COMPLETED,358.50
CARD_PAYMENT,Current,2026-02-03 11:00:00,,Hotel Ficticio,-80.00,0.00,EUR,PENDING,
CARD_PAYMENT,Current,2026-02-03 12:00:00,,Tienda Ficticia,-15.00,0.00,EUR,REVERTED,
FEE,Current,2026-02-04 00:00:00,2026-02-04 00:00:00,Plan de empresa,0.00,7.00,EUR,COMPLETED,351.50
TRANSFER,Current,2026-02-05 10:00:00,2026-02-05 10:00:00,To pocket Impuestos,-100.00,0.00,EUR,COMPLETED,251.50
TRANSFER,Savings,2026-02-05 10:00:00,2026-02-05 10:00:00,To pocket Impuestos,100.00,0.00,EUR,COMPLETED,100.00
CARD_PAYMENT,Current,2026-02-06 11:00:00,2026-02-06 12:00:00,Ficticio Inc,-30.00,0.00,USD,COMPLETED,70.00
"""


def test_revolut():
    """La comisión va aparte (el pago sigue siendo de lo que dice la factura), lo pendiente y lo anulado no cuentan, lo que va en dólares
    no son euros y los ahorros son otra cuenta, con su saldo."""
    esperado = [("2026-02-01", "Payment from Cliente Inventado", 500, 500), ("2026-02-02", "To Taller Ficticio SL", -121, 379), ("2026-02-02", "Comisión del banco", -.5, 378.5),
                ("2026-02-03", "Papelería Inventada", -20, 358.5), ("2026-02-04", "Comisión del banco | Plan de empresa", -7, 351.5), ("2026-02-05", "To pocket Impuestos", -100, 251.5)]
    corriente, ahorros = leer(REVOLUT.encode())
    assert movs(REVOLUT) == esperado and corriente["cuenta"] == "" and (corriente["sin_hacer"], corriente["otras"], corriente["saltadas"]) == (2, {"USD": 1}, 0)
    assert ahorros["cuenta"] == "Savings" and movs(REVOLUT, cuenta=1) == [("2026-02-05", "To pocket Impuestos", 100, 100)]
    # el mismo en español, del último al primero
    titulo, *filas = REVOLUT.replace("Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance",
                                     "Tipo,Producto,Fecha de inicio,Fecha de finalización,Descripción,Importe,Comisión,Divisa,State,Saldo").replace("Current", "Actual").replace(
        "COMPLETED", "COMPLETADO").replace("PENDING", "PENDIENTE").replace("REVERTED", "REVERTIDO").splitlines()
    assert sorted(movs("\n".join([titulo, *filas[::-1]]))) == sorted(esperado)
    with pytest.raises(NoSeEntiende, match=r"no está en euros \(USD\)"):
        leer(REVOLUT.replace(",EUR,", ",USD,").encode())


def test_revolut_business():
    """Aquí la comisión va en negativo, y el total dice cuánto ha salido con ella."""
    texto = ("Date started (UTC),Date completed (UTC),ID,Type,State,Description,Reference,Payer,Card number,Orig currency,Orig amount,Payment currency,Amount,Total amount,Exchange rate,Fee,Fee currency,Balance,Account\n"
             "2026-02-02,2026-02-02,a1,TRANSFER,COMPLETED,To Taller Ficticio SL,F-77,Ana,,EUR,-121.00,EUR,-121.00,-121.20,,-0.20,EUR,378.80,Main\n"
             "2026-02-01,2026-02-01,a2,TOPUP,COMPLETED,Money added from Cliente Inventado,,,,EUR,500.00,EUR,500.00,500.00,,0.00,EUR,500.00,Main\n"
             "2026-02-03,,a3,TRANSFER,CREATED,To Hielo Ficticio,,Ana,,EUR,-10.00,EUR,-10.00,-10.00,,0.00,EUR,,Main\n")
    assert movs(texto) == [("2026-02-02", "To Taller Ficticio SL | F-77", -121, 379), ("2026-02-02", "Comisión del banco", -.2, 378.8), ("2026-02-01", "Money added from Cliente Inventado", 500, 500)]


def test_wise():
    """«Total fees» ya va dentro del importe."""
    texto = ('"TransferWise ID",Date,Amount,Currency,Description,"Payment Reference","Running Balance","Exchange From","Exchange To","Exchange Rate","Payer Name","Payee Name","Payee Account Number",Merchant,"Card Last Four Digits","Card Holder Full Name",Attachment,Note,"Total fees"\n'
             'T-2,05-02-2026,-50.60,EUR,Sent money to Hielo Ficticio,F-9,149.40,,,,,Hielo Ficticio,ES00,,,,,,0.60\nT-1,04-02-2026,200.00,EUR,Received money from Cliente Inventado,,200.00,,,,Cliente Inventado,,,,,,,,0.00\n')
    assert movs(texto) == [("2026-02-05", "Sent money to Hielo Ficticio | F-9 | Hielo Ficticio", -50.6, 149.4), ("2026-02-04", "Received money from Cliente Inventado | Cliente Inventado", 200, 200)]


def test_qonto_y_paypal():
    qonto = ("Transaction ID;Operation date (UTC);Operation date (local);Settlement date (UTC);Settlement date (local);Counterparty name;Payment method;Reference;Total amount (incl. VAT);Currency;Total amount (incl. VAT) (local);Currency (local)\n"
             "q1;31-01-2026 23:10:00;01-02-2026 00:10:00;31-01-2026 23:10:00;01-02-2026 00:10:00;Taller Ficticio SL;transfer;F-77;-121,00;EUR;-121,00;EUR\n"
             "q2;03-02-2026 09:00:00;03-02-2026 10:00:00;;;Papelería Inventada;card;;-20,00;EUR;-20,00;EUR\n")
    assert movs(qonto) == [("2026-02-01", "Taller Ficticio SL | F-77", -121)] and leer(qonto.encode())[0]["sin_hacer"] == 1
    paypal = ('"Fecha","Hora","Zona horaria","Nombre","Tipo","Estado","Divisa","Bruto","Comisión","Neto","Cantidad","Saldo"\n'
              '"03/02/2026","10:00:00","CET","Cliente Inventado","Pago web","Completado","EUR","121,00","-3,86","117,14","1","117,14"\n'
              '"04/02/2026","10:00:00","CET","Cliente Moroso","Pago web","Pendiente","EUR","50,00","0,00","50,00","1","117,14"\n'
              '"05/02/2026","10:00:00","CET","","Retirada de fondos general","Completado","EUR","-117,14","0,00","-117,14","","0,00"\n')
    assert movs(paypal) == [("2026-02-03", "Cliente Inventado", 121, 121), ("2026-02-03", "Comisión del banco", -3.86, 117.14), ("2026-02-05", "Retirada de fondos general", -117.14, 0)]
    assert leer(paypal.encode())[0]["sin_hacer"] == 1  # el pendiente no ha movido el saldo


def test_la_comision_la_dice_el_saldo():
    """Un banco que ya la ha contado en el importe: el saldo solo se mueve por él."""
    texto = "Fecha;Concepto;Importe;Comisión;Saldo\n01/02/2026;a;100;0;100\n02/02/2026;b;-10,50;0,50;89,50\n03/02/2026;c;-5;1;84,50\n"
    assert [x[2] for x in movs(texto)] == [100, -10.5, -5]


CAMT = """<?xml version="1.0" encoding="UTF-8"?>
<Document xmlns="urn:iso:std:iso:20022:tech:xsd:camt.053.001.0{v}"><BkToCstmrStmt><GrpHdr><MsgId>1</MsgId></GrpHdr><Stmt><Id>1</Id>
<Acct><Id><IBAN>ES91 2100 0418 4502 0005 1332</IBAN></Id><Ccy>EUR</Ccy></Acct>
<Bal><Tp><CdOrPrtry><Cd>OPBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">100.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2026-01-31</Dt></Dt></Bal>
<Bal><Tp><CdOrPrtry><Cd>CLBD</Cd></CdOrPrtry></Tp><Amt Ccy="EUR">{fin}</Amt><CdtDbtInd>CRDT</CdtDbtInd><Dt><Dt>2026-02-28</Dt></Dt></Bal>
<Ntry><Amt Ccy="EUR">242.00</Amt><CdtDbtInd>CRDT</CdtDbtInd><Sts>{hecho}</Sts><BookgDt><DtTm>2026-02-04T10:00:00</DtTm></BookgDt>
 <NtryDtls><TxDtls><RltdPties><Dbtr>{cliente}</Dbtr><Cdtr>{yo}</Cdtr></RltdPties><RmtInf><Ustrd>F2026-00001</Ustrd></RmtInf></TxDtls></NtryDtls></Ntry>
<Ntry><Amt Ccy="EUR">121.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>{hecho}</Sts><BookgDt><Dt>2026-02-03</Dt></BookgDt>
 <NtryDtls><TxDtls><RltdPties><Dbtr>{yo}</Dbtr><Cdtr>{taller}</Cdtr></RltdPties></TxDtls></NtryDtls><AddtlNtryInf>RECIBO SEPA</AddtlNtryInf></Ntry>
<Ntry><Amt Ccy="EUR">9.00</Amt><CdtDbtInd>DBIT</CdtDbtInd><Sts>{pendiente}</Sts><ValDt><Dt>2026-02-28</Dt></ValDt></Ntry>
</Stmt></BkToCstmrStmt></Document>"""


@pytest.mark.parametrize("v", ["2", "8"])
def test_camt053(v):
    nombre, estado = ("<Nm>{}</Nm>", "{}") if v == "2" else ("<Pty><Nm>{}</Nm></Pty>", "<Cd>{}</Cd>")
    datos = {"v": v, "hecho": estado.format("BOOK"), "pendiente": estado.format("PDNG"),
             **{k: nombre.format(x) for k, x in (("cliente", "Cliente Inventado"), ("yo", "Yo Inventado"), ("taller", "Taller Ficticio SL"))}}
    c, = leer(CAMT.format(fin="221.00", **datos).encode())
    assert c["cuenta"] == "210004180200051332" and c["sin_hacer"] == 1  # como en Norma 43: sin los dígitos de control
    assert [(m["fecha"], m["texto"], m["importe"], m["saldo"]) for m in c["movimientos"]] == [
        ("2026-02-03", "RECIBO SEPA | Taller Ficticio SL", -121, -21), ("2026-02-04", "Cliente Inventado | F2026-00001", 242, 221)]
    with pytest.raises(NoSeEntiende, match="no cuadra con los movimientos"):
        leer(CAMT.format(fin="221.01", **datos).encode())
    with pytest.raises(NoSeEntiende, match=r"no está en euros \(USD\)"):
        leer(CAMT.format(fin="221.00", **datos).replace('"EUR"', '"USD"').encode())
    for roto in (CAMT.format(fin="221.00", **datos)[:-30], CAMT.format(fin="nan", **datos), '<!DOCTYPE x [<!ENTITY a "b">]>' + CAMT.format(fin="221.00", **datos)[38:]):
        with pytest.raises(NoSeEntiende):
            leer(roto.encode())


def test_una_pagina_web_que_se_llama_xls():
    html = ("<html><head><style>td {color: red}</style></head><body><table><tr><td colspan=3>Movimientos de la cuenta ES91 2100 0418 4502 0005 1332</td></tr></table>"
            "<table><tr><th>Fecha Operaci&oacute;n</th><th colspan='2'>Concepto</th><th>Importe</th><th>Saldo</th></tr>"
            "<tr><td> 03/02/2026 </td><td>RECIBO<br>TALLER FICTICIO</td><td></td><td>-1.121,00</td><td>&nbsp;379,00&nbsp;&euro;</td></tr></table></body></html>")
    assert movs(html) == [("2026-02-03", "RECIBO TALLER FICTICIO", -1121, 379)] and leer(html.encode("cp1252", "xmlcharrefreplace"))[0]["cuenta"] == "210004180200051332"
    with pytest.raises(NoSeEntiende, match="página web"):
        leer(b"<html><table><tr><td>Hola</td></tr></table>")
    excel_2003 = """<?xml version="1.0"?><?mso-application progid="Excel.Sheet"?><Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"
        xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet"><Worksheet ss:Name="Hoja1"><Table><Row><Cell ss:MergeAcross="3"><Data ss:Type="String">Cuenta</Data></Cell></Row>
        <Row><Cell><Data ss:Type="String">Fecha</Data></Cell><Cell><Data ss:Type="String">Concepto</Data></Cell><Cell><Data ss:Type="String">Más datos</Data></Cell><Cell><Data ss:Type="String">Importe</Data></Cell></Row>
        <Row><Cell><Data ss:Type="DateTime">2026-02-03T00:00:00.000</Data></Cell><Cell><Data ss:Type="String">RECIBO</Data></Cell><Cell ss:Index="4"><Data ss:Type="Number">-1121.1000000000001</Data></Cell></Row>
        </Table></Worksheet></Workbook>"""
    assert movs(excel_2003) == [("2026-02-03", "RECIBO", -1121.1)]


def test_texto_unicode_y_fechas_del_reves():
    texto = "Fecha\tConcepto\tImporte\n2026/02/03\tRecibo de la peña\t-12,10\n"
    assert movs(texto, "utf-16") == [("2026-02-03", "Recibo de la peña", -12.1)] == movs(texto)


def test_el_banco_con_un_extracto_de_estos(b):  # noqa: F811
    banco = Banco(b)
    assert banco.meter("revolut.csv", REVOLUT.encode()) == {"nuevos": 7, "repetidos": 0, "saltadas": 0, "sin_hacer": 2, "otras": {"USD": 1}}
    assert banco.meter("revolut.csv", REVOLUT.encode())["repetidos"] == 7  # los mismos, por el saldo: no se pregunta de qué cuenta es
    assert banco.saldos() == [{"cuenta": "", "saldo": 251.5, "fecha": "2026-02-05"}, {"cuenta": "Savings", "saldo": 100, "fecha": "2026-02-05"}]
    comision = next(m["id"] for m in banco.ver()["movimientos"] if m["texto"] == "Comisión del banco")
    banco.no_lleva(comision, "G24")  # dicho una vez, las del mes siguiente ya se saben
    marzo = "\n".join([REVOLUT.splitlines()[0], "TRANSFER,Current,2026-03-02 10:00:00,2026-03-02 10:00:02,To Hielo Ficticio,-10.00,0.30,EUR,COMPLETED,241.20"])
    assert banco.meter("marzo.csv", marzo.encode())["nuevos"] == 2
    assert [(m["importe"], m["estado"], m["gasto"]) for m in banco.ver()["movimientos"] if m["fecha"] == "2026-03-02" and m["texto"] == "Comisión del banco"] == [(-.3, "no_lleva", "G24")]


# --- Lo que un extracto no dice, o dice de otra manera ---

VISTOS = [("2026-12-01", "ALQUILER", -1020, 6588.83), ("2026-12-03", "ABONO TPV", 1622, 8210.83), ("2026-12-10", "RECIBO BEBIDAS", -2376, 5834.83), ("2026-12-10", "COMPRA TARJ", -1320, 4514.83),
          ("2026-12-11", "ABONO TPV", 1711.45, 6226.28), ("2026-12-15", "COMISION", -10, 6216.28)]


def hojas(*de_cada):
    """Un Excel con esas hojas: [(título, filas)]."""
    libro, sale = openpyxl.Workbook(), io.BytesIO()
    libro.remove(libro.active)
    for titulo, filas in de_cada:
        h = libro.create_sheet(titulo)
        for fila in filas:
            h.append(fila)
    libro.save(sale)
    return sale.getvalue()


def a_mano(n):
    return f"{n:,.2f}".translate(str.maketrans(",.", ".,"))


@pytest.mark.parametrize("titulos, signo", [
    ([["Fecha", None, "Concepto", "Importe", None, "Saldo"], ["Operación", "Valor", None, "Cargo", "Abono", None]], 1),
    ([["Fecha", None, "Concepto", "Importe", None, "Saldo"], ["Operación", "Valor", None, "Cargo", "Abono", None]], -1),
    ([[None, None, None, "Importe"], ["Fecha operación", "Fecha valor", "Concepto", "Cargo", "Abono", "Saldo"]], 1)])
def test_los_titulos_en_dos_filas(titulos, signo):
    """«Importe» encima de «Cargo» y «Abono»: se leía solo la fila de arriba, los pagos entraban como dinero cobrado y los abonos desaparecían."""
    filas = [["Cuenta", "ES00 1111 2222 0033 3333 4444"], [], *titulos]
    filas += [[date.fromisoformat(f), date.fromisoformat(f), t, signo * abs(n) if n < 0 else None, n if n > 0 else None, s] for f, t, n, s in VISTOS]
    crudo = hojas(("Movimientos", filas))
    assert movs(crudo) == VISTOS and leer(crudo)[0]["saltadas"] == 0 and leer(crudo)[0]["cuenta"] == "111122223333334444"


def test_la_moneda_debajo_del_titulo():
    filas = [["Fecha", "Fecha", "Concepto", "Importe", "Saldo"], ["operación", "valor", None, "(EUR)", "(EUR)"]] + [[date.fromisoformat(f), None, t, n, s] for f, t, n, s in VISTOS]
    assert movs(hojas(("Hoja1", filas))) == VISTOS and leer(hojas(("Hoja1", filas)))[0]["saltadas"] == 0


@pytest.mark.parametrize("titulo, sale, entra", [("D/H", "D", "H"), ("Tipo", "Cargo", "Abono"), ("Signo", "-", "+"), ("Mov.", "C", "A")])
@pytest.mark.parametrize("con_saldo", [True, False])
def test_el_signo_en_su_columna(titulo, sale, entra, con_saldo):
    """El importe sin signo y al lado si es un cargo o un abono: los diecisiete movimientos de un mes entraban todos como ingresos, sin ningún aviso."""
    texto = f"Fecha;Concepto;Importe;{titulo}{';Saldo' * con_saldo}\n" + "".join(
        f"{'/'.join(reversed(f.split('-')))};{t};{a_mano(abs(n))};{sale if n < 0 else entra}{';' + a_mano(s) if con_saldo else ''}\n" for f, t, n, s in VISTOS)
    assert [x[:3] for x in movs(texto)] == [x[:3] for x in VISTOS] and "notas" not in leer(texto.encode())[0]


@pytest.mark.parametrize("al_reves", [False, True])
def test_si_nada_dice_el_signo_lo_dicen_los_saldos(al_reves):
    """Del más antiguo no lo dice nadie: no se añade, y se avisa."""
    lineas = [f"{'/'.join(reversed(f.split('-')))};{t};{a_mano(abs(n))};{a_mano(s)}\n" for f, t, n, s in VISTOS]
    c, = leer(("Fecha;Concepto;Importe;Saldo\n" + "".join(lineas[::-1] if al_reves else lineas)).encode())
    assert sorted((m["fecha"], m["texto"], m["importe"], m["saldo"]) for m in c["movimientos"]) == sorted(VISTOS[1:]) and c["saltadas"] == 0
    assert "se ha sabido por el saldo" in c["notas"][0] and "01/12/2026, «ALQUILER», de 1.020,00 €) no se puede saber, y no se ha añadido" in c["notas"][0]
    # con el Debe y el Haber de otro programa, lo que entra en el banco va al Debe: están todos al revés, y así se sabe también el del más antiguo
    c, = leer(("Fecha;Concepto;Debe;Haber;Saldo\n" + "".join(f"{f};{t};{a_mano(n) if n > 0 else ''};{a_mano(-n) if n < 0 else ''};{a_mano(s)}\n" for f, t, n, s in VISTOS)).encode())
    assert [(m["fecha"], m["texto"], m["importe"], m["saldo"]) for m in c["movimientos"]] == VISTOS and c["saltadas"] == 0 and "al revés" in c["notas"][0]


def test_seis_cuotas_iguales_y_sin_signo():
    """Con todos los importes iguales, al revés también casan los saldos: lo desmienten las fechas."""
    texto = "Fecha;Concepto;Importe;Saldo\n" + "".join(f"0{n}/0{n}/2026;CUOTA {n};392,22;{a_mano(5000 - 392.22 * n)}\n" for n in range(1, 7))
    assert [x[2] for x in movs(texto)] == [-392.22] * 5
    texto = "Fecha;Concepto;Importe;Saldo\n" + "".join(f"0{n}/0{n}/2026;TRASPASO {n};392,22;{a_mano(5000 + 392.22 * n)}\n" for n in range(1, 7))
    assert [x[2] for x in movs(texto)] == [392.22] * 6 and "notas" not in leer(texto.encode())[0]


@pytest.mark.parametrize("cab, fila", [("Importe", "{}"), ("Cargo;Abono", ";{}"), ("Importe;D/H", "{};H")])
def test_a_la_cuenta_de_ahorro_le_falta_un_mes(cab, fila):
    """Todo entra y falta algo en medio: eso es un hueco y no un signo mal leído. Se perdía el primero, y el siguiente entraba como un pago."""
    texto = f"Fecha;Concepto;{cab};Saldo\n" + "".join(f"01/{mes}/2026;TRASPASO;{fila.format('100,00')};{saldo}\n" for mes, saldo in (("10", "1.100,00"), ("11", "1.300,00"), ("12", "1.400,00")))
    c, = leer(texto.encode())
    assert [(m["importe"], m["saldo"]) for m in c["movimientos"]] == [(100, 1100), (100, 1300), (100, 1400)] and "notas" not in c and not c["saltadas"]


def test_sin_signo_y_con_huecos_no_se_adivina():
    """Algo sale (el saldo baja), y con días que faltan no se sabe qué más: no entra nada."""
    texto = "Fecha;Concepto;Importe;Saldo\n01/10/2026;LUZ;50,00;950,00\n05/10/2026;AGUA;30,00;920,00\n20/10/2026;CAFE;12,00;700,00\n21/10/2026;TPV;80,00;780,00\n"
    with pytest.raises(NoSeEntiende, match="no dice qué importes salen y cuáles entran, y por el saldo tampoco se sabe"):
        leer(texto.encode())
    assert [x[2] for x in movs(texto.replace(";50,00", ";-50,00").replace(";30,00", ";-30,00").replace(";12,00", ";-12,00"))] == [-50, -30, -12, 80]


def test_sin_signo_ni_saldo_se_avisa():
    c, = leer(b"Fecha;Concepto;Importe\n01/10/2026;RECIBO LUZ;50,00\n02/10/2026;ABONO TPV;60,00\n")
    assert [m["importe"] for m in c["movimientos"]] == [50, 60] and "también «RECIBO LUZ»: no dice qué importes salen" in c["notas"][0]
    for texto in ("DEVOLUCION RECIBO LUZ", "ABONO TPV", "TRANSFERENCIA DE UN CLIENTE"):
        assert "notas" not in leer(f"Fecha;Concepto;Importe\n01/10/2026;{texto};50,00\n".encode())[0]
    assert "notas" not in leer(b"Fecha;Concepto;Importe\n01/10/2026;RECIBO LUZ;+50,00\n")[0]  # lo dice


def test_otras_maneras_de_decir_el_signo():
    def importes(cab, *filas):
        return [x[2] for x in movs(f"Fecha;Concepto;{cab}\n" + "".join(f"0{n}/10/2026;X;{f}\n" for n, f in enumerate(filas, 1)))]
    assert importes("Importe;Tipo", "50,00;DB", "60,00;CR") == [-50, 60] == importes("Importe;Clase", "50,00;Cargos", "60,00;Abonos")
    assert importes("Débito;Crédito", "50,00;", ";60,00") == [-50, 60] == importes("Càrrec;Abonament", "50,00;-", "-;60,00")
    assert importes("Importe", "(50,00)", "60,00") == [-50, 60] == importes("Importe;Signo", "50,00;-", "60,00;")
    # un guion donde no hay nada que decir, o la palabra «pago», no son el signo: se leían todos como pagos
    assert importes("Importe;Más datos", "50,00;-", "60,00;-") == [50, 60] == importes("Importe;Tipo", "50,00;Pago", "60,00;Pago")


def test_lo_que_no_casa_con_su_saldo_no_entra():
    """Con las columnas mal entendidas, el fichero lo desmentía con sus propios saldos y nadie lo miraba. Uno filtrado, o al que le han quitado filas, tampoco vale."""
    cab, linea = "Fecha;Concepto;Importe;Saldo\n", "{};{};{:.2f};{:.2f}\n".format
    solo_pagos = cab + "".join(linea(f, t, n, s) for f, t, n, s in VISTOS if n < 0)
    with pytest.raises(NoSeEntiende, match=r"No se ha añadido nada: los importes de ese fichero no casan con su columna del saldo \(el 10/12/2026, «RECIBO BEBIDAS» es de -2.376,00 € y el saldo pasa "
                                           r"de 6.588,83 € a 5.834,83 €\)"):
        leer(solo_pagos.encode())
    # le falta un día: entra, y ya dirá «Banco» cuál
    assert len(movs(cab + "".join(linea(*x) for x in VISTOS if x[0] != "2026-12-11"))) == 5
    # estos bancos dan el saldo de otra manera, y sí vale: el de hoy en todas las filas, uno solo al final de cada día y los días del último al primero
    assert len(movs(cab + "".join(linea(f, t, n, 6216.28) for f, t, n, _ in VISTOS))) == 6
    del_dia = {f: s for f, _, _, s in VISTOS}
    assert len(movs(cab + "".join(linea(f, t, n, del_dia[f]) for f, t, n, _ in VISTOS))) == 6
    assert len(movs(cab + "".join(linea(*x) for x in [VISTOS[0], VISTOS[1], VISTOS[3], VISTOS[2], VISTOS[4], VISTOS[5]]))) == 6


def test_todas_las_hojas_de_un_excel():
    """Un Excel con un mes en cada hoja: se leía solo la primera (19 de 53 movimientos) y no se decía. Con una portada delante, nada."""
    titulos, a, z = ["Fecha", "Concepto", "Importe", "Saldo"], [list(x) for x in VISTOS[:2]], [list(x) for x in VISTOS[2:]]
    c, = leer(hojas(("Portada", [["Banco de Mentira"]]), ("Hasta el 9", [titulos, *a]), ("Desde el 10", [titulos, *z])))
    assert [(m["fecha"], m["texto"], m["importe"], m["saldo"]) for m in c["movimientos"]] == VISTOS and c["cuenta"] == "" and c["saltadas"] == 0
    # una cuenta en cada hoja son dos
    dos = leer(hojas(*((n, [["Cuenta", f"ES00 1111 2222 00 333333{n}"], titulos, *a]) for n in ("4444", "5555"))))
    assert [(x["cuenta"][-4:], len(x["movimientos"])) for x in dos] == [("4444", 2), ("5555", 2)]
    # y dos cuentas que no dicen su número, cada una en su hoja y con días distintos, tampoco se juntan: su saldo no sigue
    ahorro = [["2026-12-20", "TRASPASO", 50.0, 9000.0], ["2026-12-21", "TRASPASO", 50.0, 9050.0]]
    assert [len(x["movimientos"]) for x in leer(hojas(("Corriente", [titulos, *a, *z]), ("Ahorro", [titulos, *ahorro])))] == [6, 2]


def test_una_hoja_que_no_se_entiende_no_estorba():
    """El resumen que se hace la persona en otra hoja, con unas cuantas filas copiadas: antes entraba la primera hoja, y por esa no entraba nada."""
    titulos = ["Fecha", "Concepto", "Importe", "Saldo"]
    mal = [titulos, *([f, t, abs(n), s + i ** 3] for i, (f, t, n, s) in enumerate(VISTOS))]
    c, = leer(hojas(("Movimientos", [titulos, *map(list, VISTOS)]), ("Mal", mal)))
    assert len(c["movimientos"]) == 6 and c["notas"][0].startswith("En la hoja «Mal», no se ha añadido nada: ")
    with pytest.raises(NoSeEntiende, match="En la hoja «Mal», no se ha añadido nada"):
        leer(hojas(("Mal", mal), ("Peor", mal)))
    dos, = leer(hojas(("Hasta el 9", [titulos, *map(list, VISTOS[:2])]), ("Desde el 10", [titulos, *map(list, VISTOS[2:])])))
    assert dos["notas"] == ["Se han leído 2 hojas del Excel: «Hasta el 9» y «Desde el 10»."]


def test_fechas_e_importes_escritos_de_otra_manera():
    assert [x[0] for x in movs("Fecha;Concepto;Importe\n2 nov 2026;a;1,00\n03-NOV-26;b;1,00\n4 de noviembre de 2026;c;1,00\n")] == ["2026-11-02", "2026-11-03", "2026-11-04"]
    assert [x[2] for x in movs("Fecha;Concepto;Importe\n02/11/2026;a;700,00-\n02/11/2026;b;1.510,00+\n02/11/2026;c;-3,5 €\n")] == [-700, 1510, -3.5]
    # con el mes delante, si alguna no puede ser de otra manera: la del 2 de noviembre entraba como del 11 de febrero y la del 16 se perdía
    assert [x[0] for x in movs("Date,Description,Amount\n11/02/2026,a,-1.00\n11/16/2026,b,-1.00\n")] == ["2026-11-02", "2026-11-16"]
    assert [x[0] for x in movs("Fecha;Concepto;Importe\n11/02/2026;a;-1,00\n12/02/2026;b;-1,00\n")] == ["2026-02-11", "2026-02-12"]


def test_lo_que_no_se_entiende_se_dice():
    with pytest.raises(NoSeEntiende, match=r"no se entiende la fecha o el importe de ninguno\. El primero pone «ayer \| CAFE \| -2,00»"):
        leer(b"Fecha;Concepto;Importe\nayer;CAFE;-2,00\n")
    # con su fecha y su saldo es un movimiento, aunque no se le encuentre el importe; la del saldo anterior, no
    c, = leer(b"Fecha;Concepto;Importe;Saldo\n01/02/2026;SALDO ANTERIOR;;100,00\n02/02/2026;CAFE;-2,00;98,00\n03/02/2026;ABONO;;128,00\n04/02/2026;TE;-1,00;127,00\n")
    assert len(c["movimientos"]) == 2 and c["saltadas"] == 1
    with pytest.raises(NoSeEntiende, match="Si es una factura electrónica, añádela en «Facturas»"):
        leer(b'<?xml version="1.0"?><fe:Facturae xmlns:fe="x"><FileHeader/></fe:Facturae>')
    with pytest.raises(NoSeEntiende, match="aunque no lo parezca por el nombre"):
        leer(b"<html><table><tr><td>Hola</td></tr></table>")


def test_norma_43_no_parte_las_palabras():
    """Hay bancos que escriben el concepto seguido en los dos campos de 38 letras y parten la palabra donde cae: el programa ya no sabía de quién era."""
    def concepto(*campos):
        l = ["11" + "1111" + "2222" + "3333334444" + "261101" + "261130" + "2" + f"{0:014}" + "978" + "3" + "NEGOCIO", "22" + "    " + "2222" + "261106" * 2 + "04" + "017" + "1" + f"{100:014}" + "0" * 38]
        return movs("\n".join([*l, "23" + "01" + "".join(x.ljust(38) for x in campos)]).encode())[0][1]
    texto = "TRANSFERENCIA EMITIDA A FAVOR DE DISTRIBUCIONES INVENTADAS SL"
    assert concepto(texto[:38], texto[38:]) == texto and texto[37:39] == "RI"
    assert concepto("RECIBO ELECTRICA IMAGINARIA S.A. L26-1", "0") == "RECIBO ELECTRICA IMAGINARIA S.A. L26-10"
    # si no llega a la última letra, o sigue otra cosa, son dos palabras
    assert concepto("RECIBO PANADERIA", "B00000018001") == "RECIBO PANADERIA B00000018001"
    assert concepto("RECIBO DE LA PANADERIA DE MENTIRA Y CO", "123") == "RECIBO DE LA PANADERIA DE MENTIRA Y CO 123"


def test_norma_43_con_una_cosa_en_cada_campo():
    """El banco que pone en un campo qué es y en el otro de quién (se ve en que usa el segundo sin llenar el primero) no sigue ninguna palabra, tampoco si el primero se llena."""
    uno = "22    2222261106261106040171" + f"{100:014}" + "0" * 38
    campos = [("TRANSFERENCIA", "PANADERIA DE MENTIRA"), ("TRANSFERENCIA INMEDIATA A FAVOR DE CASA", "BEBIDAS DE FABULA")]
    texto = "\n".join(["11111122223333334444261101261130200000000000000978" + "3NEGOCIO", *(l for a, z in campos for l in (uno, f"2301{a[:38]:<38}{z:<38}"))])
    assert [x[1] for x in movs(texto.encode())] == ["TRANSFERENCIA PANADERIA DE MENTIRA", "TRANSFERENCIA INMEDIATA A FAVOR DE CAS BEBIDAS DE FABULA"]


def test_un_excel_que_dentro_ocupa_gigas_no_se_abre(monkeypatch):
    """Un Excel va comprimido: uno de dos megas puede llevar dentro mil, y al añadir el que manda un cliente el ordenador se quedaba sin memoria."""
    from facturas import extracto

    crudo = hojas(("Movimientos", [["Fecha", "Concepto", "Importe"], ["01/03/2026", "Pago", -5]]))
    assert movs(crudo) == [("2026-03-01", "Pago", -5)]
    s = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(crudo)) as de, zipfile.ZipFile(s, "w", zipfile.ZIP_DEFLATED) as a:
        for x in de.namelist():
            a.writestr(x, de.read(x))
        with a.open("xl/relleno.xml", "w", force_zip64=True) as h:
            for _ in range(extracto.MAX_ABIERTO // 1_000_000 + 1):
                h.write(b"0" * 1_000_000)
    assert len(s.getvalue()) < 1_000_000
    monkeypatch.setattr("openpyxl.load_workbook", lambda *a, **k: pytest.fail("se ha abierto"))
    with pytest.raises(NoSeEntiende, match="No se puede abrir ese Excel"):
        leer(s.getvalue())
