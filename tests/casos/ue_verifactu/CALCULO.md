# Perfil 5: ebanista con VERI*FACTU y operaciones con la UE — cómo sale `esperado.json`

Calculado a mano, sin el programa. Todo inventado. Ebanista (468.1, A03), persona física, régimen general y estimación directa
simplificada. Beneficio de 2025: 20.000. Factura con el programa en el entorno de pruebas de VERI*FACTU, sin enviar nada a la AEAT.

## Facturas emitidas

| Fecha | Factura | Cliente | Base | IVA | Cómo va |
|---|---|---|---|---|---|
| 20-ene | F2026-00001 | Hotel (España) | 8.000 | 1.680 | 21 % |
| 10-feb | F2026-00002 | Francia, empresa | 3.000 | 0 | entrega intracomunitaria (E5): 303 casilla 59, 349 clave E |
| 15-mar | T2026-00001 | particular | 300 | 63 | simplificada, 21 % |
| 10-abr | F2026-00003 | Hotel | 12.000 | 2.520 | 21 % |
| 5-may | F2026-00004 | Alemania, empresa | 1.500 | 0 | servicio no sujeto en España (N2): 303 casilla 59, 349 clave S |
| 20-may | F2026-00005 | Hotel | 12.000 | 2.520 | repetida por error: **anulada**, no cuenta |
| 15-jun | R2026-00001 | Hotel | −500 | −105 | rectifica la 00003: 303 casillas 14-15 |
| 10-sep | F2026-00006 | Francia | 2.000 | 0 | E5 |
| 20-nov | F2026-00007 | Hotel | 9.000 | 1.890 | 21 % |

Registros VERI*FACTU: 9 altas y 1 anulación, encadenados. El lote cumple el esquema de la AEAT (`SuministroLR.xsd`, con xmllint).
Como no se envían, el trimestre avisa de que hay registros sin enviar.

## Compras

- **Madera de Portugal** (adquisición intracomunitaria de bienes; el IVA lo declara el comprador al 21 %, en las dos columnas del 303:
  casillas 10-11 y 36-37): 2.000, 3.000, 1.500 y 2.500.
- **Programa de Irlanda**, 50 al mes (adquisición intracomunitaria de servicios; igual en el 303, clave I en el 349): 150 al trimestre.
- **Barnices** (España): 600 + 126 cada trimestre.
- **Alquiler de la nave** a una sociedad: 700 + 147 al mes, con retención del 19 % (133). Al trimestre: 2.100 / 441 y retención 399.
- **Sierra de mesa** el 1-feb: 3.500 + 735 (bien de inversión). Maquinaria al 12 % por días: 67,89 (1T), 104,71 (2T), 105,87 (3T) y
  105,86 (4T).
- **Cuota de autónomo:** 900 al trimestre.

## 303

| | 1T | 2T | 3T | 4T |
|---|---|---|---|---|
| 07-09 al 21 % | 8.300 / 1.743 | 12.000 / 2.520 | 0 | 9.000 / 1.890 |
| 14-15 rectificativa | — | −500 / −105 | — | — |
| 10-11 compras en la UE | 2.150 / 451,50 | 3.150 / 661,50 | 1.650 / 346,50 | 2.650 / 556,50 |
| 27 | 2.194,50 | 3.076,50 | 346,50 | 2.446,50 |
| 28-29 corrientes (barnices y nave) | 2.700 / 567 | 2.700 / 567 | 2.700 / 567 | 2.700 / 567 |
| 30-31 inversión | 3.500 / 735 | — | — | — |
| 36-37 compras en la UE | 2.150 / 451,50 | 3.150 / 661,50 | 1.650 / 346,50 | 2.650 / 556,50 |
| 45 | 1.753,50 | 1.228,50 | 913,50 | 1.123,50 |
| 46 | 441 | 1.848 | −567 | 1.323 |
| 59 (UE, sin IVA) | 3.000 | 1.500 | 2.000 | — |
| 71 | **441** | **1.848** | **−567** | 1.323 − 567 = **756** |

## 130

Ingresos (bases, sin la anulada): 11.300, 13.000, 2.000 y 9.000. Gastos (bases de las compras, nave, autónomo y amortización):
5.817,89, 6.854,71, 5.355,87 y 6.355,86.

| | 1T | 2T | 3T | 4T |
|---|---|---|---|---|
| 01 | 11.300 | 24.300 | 26.300 | 35.300 |
| gastos acumulados | 5.817,89 | 12.672,60 | 18.028,47 | 24.384,33 |
| difícil justificación | 274,11 | 581,37 | 413,58 | 10 % = 1.091,57 |
| 02 | 6.092,00 | 13.253,97 | 18.442,05 | 25.475,90 |
| 04 (20 %) | 1.041,60 | 2.209,21 | 1.571,59 | 1.964,82 |
| 05 | 0 | 1.041,60 | 2.209,21 | 2.209,21 |
| 19 | **1.041,60** | **1.167,61** | 0 (07 = −637,62) | 0 (07 = −244,39) |

## Año

- **115:** 2.100 y 399 cada trimestre. **180:** 8.400 y 1.596.
- **349 por trimestre:** E Francia 3.000 (1T) y 2.000 (3T); S Alemania 1.500 (2T); A Portugal 2.000 / 3.000 / 1.500 / 2.500; I Irlanda
  150 cada trimestre.
- **347:**
  - Hotel (ventas, B): 9.680 + (14.520 − 605) + 0 + 10.890 = 34.485.
  - Sierra (compras, A): 4.235 en el 1T.
  - No entran la nave (con retención, va al 180), los de la UE (van al 349), los barnices (2.904) ni la simplificada sin NIF.
- **390:**
  - Devengado al 21 %: 29.300 / 6.153 (05-06), con la rectificativa en 29-30 (−500 / −105). Adquisiciones intracomunitarias de bienes:
    9.000 / 1.890 (25-26); de servicios: 600 / 126 (551-552). Total devengado (47): 8.064.
  - Deducible: corrientes 10.800 / 2.268 (605-606), inversión 3.500 / 735 (613-614), bienes de la UE 9.000 / 1.890 (629-630) y
    servicios de la UE 600 / 126 (637-638). Suma (64): 5.019.
  - Resultado (65): 3.045 = 441 + 1.848 − 567 + 1.323.
  - Volumen: 99 = 28.800 (sin lo intracomunitario), 103 = 6.500 (entregas y servicios intracomunitarios), 108 = 35.300.

## Lo que destapó

Nada en las cuentas: 145 de 145 a la primera. Un detalle para la interfaz: las facturas electrónicas de Portugal e Irlanda, sin IVA por
ser intracomunitarias, salen a revisar con «sin IVA: mira si es exenta o si el IVA lo declaras tú». Podría reconocer que son de la UE.
