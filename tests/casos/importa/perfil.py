"""Perfil 20: mayorista autónoma que compra fuera de la Unión Europea. El IVA de lo que importa no está en la factura de quien se lo vende, sino
en el documento de la aduana (el DUA), y casi siempre lo adelanta la agencia que lo trae, que lo cobra en su factura en un renglón sin IVA.

En el año pasa lo que puede pasar: el ejemplo de la AEAT (la agencia nombra el DUA y cobra además un servicio exento), una importación que paga
ella en la aduana, un paquete de poco valor (H7), libros y marionetas en el mismo DUA (al 4 % y al 21 %) y una máquina para el negocio.
Inventado. Las cuentas a mano, en CALCULO.md; el resultado, en esperado.json."""

from comun import Caso, _es

from facturas.cuentas import preparar

AÑO = 2026
NOMBRE, NIF = "Importadora Inventada", "00000050G"
CLIENTE = ("Jugueterías de Mentira SL", "B00310011")
FUERA = ("O", "Not subject to Spanish VAT")
HERRAMIENTA, JUGUETES = ("Imaginary Tools Inc", "US987654321"), ("Fictional Toys Co Ltd", "CN9144030000000")
LAMINAS, LIBROS, MAQUINA = ("Invented Prints Ltd", "GB123456789"), ("Make-Believe Books Inc", "US555000111"), ("Fantasy Machines KK", "JP5010001000000")
TRANSITARIO, NAVIERA = ("Transitarios de Fábula SL", "B00310029"), ("Navieras Imaginarias SL", "B00310037")
MENSAJERIA = ("Mensajería Ficticia SA", "A00310045")
DUA = {"herramienta": "26ES00080110012345", "juguetes": "26ES00460110004321", "laminas": "26ESH7A012345678R4", "libros": "26ES00280110098765",
       "maquina": "26ES00460110077777"}


def dua(numero, dia, aduana, vende, pais, tributos, h7=False):
    """El texto de un documento de la aduana, con los títulos de las casillas de sus instrucciones. `tributos`: [(clase, base, tipo, cuota)]."""
    a, m, d = dia.split("-")
    filas = "\n".join(f"   {c}      {_es(b):>12}      {_es(t):>5} %     {_es(q):>10}      R" for c, b, t, q in tributos)
    return f"""{'DECLARACIÓN DE IMPORTACIÓN DE ENVÍOS DE ESCASO VALOR (H7)' if h7 else 'DOCUMENTO ÚNICO ADMINISTRATIVO                  1 DECLARACIÓN  IM  A'}
 A ADUANA DE DESPACHO  {aduana}                       MRN {numero}
                                                         Fecha de admisión: {d}/{m}/{a}
 2 Expedidor/Exportador
   {vende}                                                {pais}
 8 Destinatario   Nº {NIF}
   {NOMBRE}
 14 Declarante/Representante   {TRANSITARIO[0]}   {TRANSITARIO[1]}
 15 País de expedición/exportación  {pais}       22 Divisa e importe total factura  USD
 31 Bultos y descripción de las mercancías          33 Código de las mercancías
 35 Masa bruta (kg)   214,00        38 Masa neta (kg)   190,00        46 Valor estadístico
 47 Cálculo de los tributos
   Clase        Base imponible      Tipo           Importe      MP
{filas}
   Total:                                      {_es(sum(x[3] for x in tributos)):>10}
"""


def agencia(quien, numero, dia, servicio, sin_iva, nota=""):
    """El texto de la factura de quien trae la mercancía. `sin_iva`: [(concepto, importe)] de lo que cobra sin IVA."""
    a, m, d = dia.split("-")
    cuota, total = round(servicio[1] * .21, 2), round(sum(n for _, n in sin_iva), 2)
    renglones = "\n".join(f"  {c:<52}{_es(n):>12}     0 %" for c, n in sin_iva)
    return f"""{quien[0]}    CIF {quien[1]}                         FACTURA Nº {numero}
Inscrita en el Registro Mercantil de Ninguna Parte            Fecha: {d}/{m}/{a}
Cliente: {NOMBRE}   NIF {NIF}
{nota}
  {servicio[0]:<52}{_es(servicio[1]):>12}    21 %
{renglones}

  Base al 21 %   {_es(servicio[1])}    IVA 21 %   {_es(cuota)}
  Sin IVA        {_es(total)}
  TOTAL FACTURA                                      {_es(servicio[1] + cuota + total)} €
Forma de pago: transferencia          Vencimiento: a la vista
"""


def crear(carpeta):
    c = Caso(carpeta, NOMBRE, NIF, AÑO)
    c.datos = {"epigrafe": "619.9", "beneficio_anterior": "20.000"}
    c.renta = {"comunidad": "madrid", "nacimiento": "1980"}
    for t, base in ((1, 18000), (2, 12000), (3, 10000), (4, 20000)):
        c.ingreso(f"{AÑO}-{3 * t:02d}-15", f"26-{t:03d}", CLIENTE[1], CLIENTE[0], base)
    for mes in range(1, 13):
        c.otro(f"{AÑO}-{mes:02d}-28", "G45", "Cuota de autónomo", 300)

    def traida(quien, numero, dia, servicio, sin_iva, nota=""):
        """La factura de la agencia, leída como la lee el lector: su renglón al 21 % y lo demás, junto, al 0 %."""
        cuota, resto = round(servicio[1] * .21, 2), round(sum(n for _, n in sin_iva), 2)
        c.documento(f"{quien[0]} {numero.replace('/', '-')}", agencia(quien, numero, dia, servicio, sin_iva, nota), {
            "emisor": quien[0], "nif_emisor": quien[1], "numero_factura": numero, "fecha": dia, "recargo": 0, "retencion": 0,
            "iva": [{"tipo": 0, "base": resto, "cuota": 0}, {"tipo": 21, "base": servicio[1], "cuota": cuota}], "total": round(servicio[1] + cuota + resto, 2)})

    # 1.er trimestre: el ejemplo de la AEAT. La agencia nombra el DUA y cobra, además de lo de la aduana, 300 € de un transporte exento
    c.recibida(*HERRAMIENTA, "T-881", f"{AÑO}-01-10", [("Herramienta", 6719.55, 0)], cero=FUERA)
    c.documento("DUA herramienta", dua(DUA["herramienta"], f"{AÑO}-01-20", "0801 BARCELONA", HERRAMIENTA[0], "US",
                                       [("A00", 6777.94, 3.4, 230.45), ("B00", 7250, 21, 1522.5)]))
    traida(TRANSITARIO, "2026/118", f"{AÑO}-01-28", ("Despacho de aduanas y gestión", 500),
           [("Transporte hasta el puerto (exento, art. 64 LIVA)", 300), ("IVA de la importación", 1522.5), ("Derechos de importación", 230.45)], f"Su despacho MRN {DUA['herramienta']}")
    # 2.º: lo paga ella en la aduana (carta de pago); el barco, exento, en otra factura
    c.recibida(*JUGUETES, "FT-20", f"{AÑO}-04-05", [("Juguetes de madera", 4000, 0)], cero=FUERA)
    c.recibida(*NAVIERA, "N-7", f"{AÑO}-05-10", [("Flete marítimo", 200, 0)])
    c.documento("DUA juguetes", dua(DUA["juguetes"], f"{AÑO}-05-15", "4601 VALENCIA", JUGUETES[0], "CN", [("A00", 4200, 2.5, 105), ("B00", 4305, 21, 904.05)]))
    # 3.º: un paquete de poco valor, y libros y marionetas en el mismo envío. Estas agencias no dicen qué DUA es, pero cobran justo lo suyo
    c.recibida(*LAMINAS, "IP-5", f"{AÑO}-07-02", [("Láminas", 100, 0)], cero=FUERA)
    c.documento("H7 láminas", dua(DUA["laminas"], f"{AÑO}-07-10", "2801 MADRID", LAMINAS[0], "GB", [("B00", 110, 21, 23.1)], h7=True))
    traida(MENSAJERIA, "MF-900", f"{AÑO}-07-20", ("Gestión de aduana", 15), [("IVA importación", 23.1)])
    c.recibida(*LIBROS, "MB-3", f"{AÑO}-08-01", [("Libros y marionetas", 1400, 0)], cero=FUERA)
    c.documento("DUA libros", dua(DUA["libros"], f"{AÑO}-08-20", "2801 MADRID", LIBROS[0], "US",
                                  [("A00", 950, 4.7, 44.65), ("B00", 500, 4, 20), ("B00", 1000, 21, 210)]))
    traida(TRANSITARIO, "2026/731", f"{AÑO}-08-31", ("Despacho de aduanas", 120), [("Impuestos y aranceles pagados por su cuenta", 274.65)])
    # 4.º: una máquina para el negocio, con su arancel, que también se amortiza. Esta factura es electrónica
    c.recibida(*MAQUINA, "FM-1", f"{AÑO}-10-01", [("Empaquetadora", 12000, 0)], cero=FUERA)
    c.documento("DUA empaquetadora", dua(DUA["maquina"], f"{AÑO}-10-15", "4601 VALENCIA", MAQUINA[0], "JP", [("A00", 12000, 1.7, 204), ("B00", 12204, 21, 2562.84)]))
    c.recibida(*TRANSITARIO, "2026/902", f"{AÑO}-10-20", [("Despacho de aduanas", 180, 21), (f"IVA y aranceles del DUA {DUA['maquina']}", 2766.84, 0)])

    for quien, pais in ((HERRAMIENTA, "US"), (JUGUETES, "CN"), (LAMINAS, "GB"), (LIBROS, "US")):
        c.trato(quien[1], "G01", pais=pais)
    for quien in (TRANSITARIO, NAVIERA, MENSAJERIA):
        c.trato(quien[1], "G22")
    c.trato(MAQUINA[1], "INV", pais="JP")
    c.trato(f"@ADUANA|{DUA['maquina']}", "INV")
    motivos = c.terminar()
    # el programa propone los dos: lo que cobra quien la vende y el arancel, que está en el DUA. Empiezan a contar el día en que llega
    nombres = {12000: "Empaquetadora", 204: "Aranceles de la empaquetadora"}
    c.bienes([{"nombre": nombres[p["valor"]], "clase": "maquinaria", "fecha": f"{AÑO}-10-15", "valor": _es(p["valor"]), "afecto": "100", "factura": p["factura"]}
              for p in preparar(c.b, AÑO, 4)["propuestas"]])
    return motivos
