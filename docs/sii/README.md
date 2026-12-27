# SII en este programa

El Suministro Inmediato de Información del IVA (arts. 62.6 y 69 bis del Reglamento del IVA) es llevar los libros registro de facturas
expedidas y recibidas en la sede de la AEAT, mandando cada factura en cuatro días (sin sábados, domingos ni festivos nacionales) y, en todo
caso, antes del día 16 del mes siguiente al periodo de su 303 (si el 15 no es hábil, el primero que lo sea). Lo llevan las grandes empresas
(más de 6 millones), las del registro de devolución mensual (REDEME), los grupos de IVA y quien lo elige.

## De dónde sale cada cosa

Sede de la AEAT, «SII. Información técnica», versión 1.1, descargado el 2026-12-20:

| Qué | Documento | Cómo se comprueba |
|---|---|---|
| Registros | `SuministroLR.xsd`, `SuministroInformacion.xsd` (en esta carpeta; en la sede, `SuministroLR.xml`) | Los lotes de todos los perfiles validan con `xmllint` (`tests/test_sii.py`) |
| Respuestas | `RespuestaSuministro.xsd` (en la sede, `RespuestaSuministro.xml`) | Una respuesta de ejemplo en las pruebas |
| Direcciones | `SuministroFactEmitidas.wsdl`, `SuministroFactRecibidas.wsdl` | Las de pruebas son `prewww1.aeat.es` |
| Reglas | «Validaciones y errores» v1.1 y «Descripción del servicio web» v1.1 (PDF de la sede, no copiados) | Ver abajo |

## Cómo se hace

- `facturas/sii.py` saca un registro por factura de los mismos ingresos y gastos del trimestre (`cuentas.preparar`): las emitidas con el
  programa dan su tipo (F1, F2, R1, R5), su fecha de expedición, su descripción y lo que rectifican; las escritas a mano se clasifican como
  en los libros (F1 con NIF, F2 o F4 sin él, R4 o R5 en negativo).
- Desglose por tipo de operación (entrega o servicio) cuando la otra parte es de fuera o su NIF empieza por N, salvo en F2, F4 y R5.
  Exportación y entrega intracomunitaria (E2-E5) son entregas; lo no sujeto y las otras exenciones, servicios (o bienes en la venta a
  distancia de la ventanilla única); las ventas con IVA a clientes de fuera, lo que diga «Datos del año» (servicios si no dice nada).
- Claves de régimen: 17 ventanilla única, 02 exportación, 08 IGIC/IPSI, 07 criterio de caja, 09 adquisición intracomunitaria, 01 lo demás.
- El periodo de cada registro es el de su 303 (`sii.periodo_del`): el mes («03») o, si el 303 es de cada trimestre, el trimestre («1T»).
- Recibidas en el periodo del 303 que las deduce (`trimestre.reparto_303`: el de su fecha o, si llegó con ese 303 ya presentado,
  el primero abierto; en el criterio de caja, el de su fecha), para que el libro y el 303 digan lo mismo. La fecha de registro
  contable es el día en que la factura entró en el programa (`leida`, en la bandeja), y de ella sale el plazo de cuatro días; lo que la
  AEAT aceptó con la de las versiones anteriores (la fecha de la factura) no se vuelve a mandar por eso. Cuota deducible, la del
  programa (cero con recargo de equivalencia, validación 14).
- Lo aceptado se apunta en la tabla `sii` con la huella del registro. Si la factura cambia, modificación (A1); si cambia de periodo, baja en el
  viejo y modificación en el nuevo (tras la baja la AEAT la guarda anulada); si desaparece, baja con el periodo de su alta (validación 24). Un 3000 (duplicada) cuenta como dentro.
- No se manda lo que la AEAT rechazaría seguro: sin identificar a la otra parte, factura completa sin NIF o asiento resumen sin el último
  número. Sale como aviso en el trimestre.

## Cobros, pagos y bienes de inversión

- Criterio de caja (`cobros_pagos`): cada cobro de una factura emitida en caja y cada pago de una recibida (los de `caja.preparar`:
  escritos, del banco o el 31-dic del año siguiente con el medio 03) va a SuministroLRCobrosEmitidas o SuministroLRPagosRecibidas
  (`SiiFactCOBV1SOAP`, `SiiFactPAGV1SOAP`), juntos los de la misma factura y detrás de ella, que tiene que estar en el SII con la clave 07.
  Se apunta cada cobro por separado: solo se manda lo nuevo. El pago de una compra hecho antes de tener su factura va, con su fecha,
  en el periodo en que entra la factura (como en el 303).
- Libro de bienes de inversión (`bienes_inversion`, solo con prorrata, art. 61 del Reglamento): cada bien con IVA deducido en su
  periodo de regularización (5 años, 10 los inmuebles), con la prorrata definitiva del año y su regularización (la de la casilla 43),
  periodo «0A» y plazo hasta el 30 de enero (`SiiFactBIV1SOAP`).

## Empezar con el año a medias

Quien entra en el SII después del 1 de enero (por opción, desde el trimestre siguiente al que lo elige, art. 68 bis del Reglamento del IVA; o
en la devolución mensual al empezar la actividad) manda también las facturas de ese año anteriores, hasta el 31 de diciembre (art. 68 ter), y
no presenta ni el 390 ni el 347 de ese año (preguntas 1.18 y 1.20 de la AEAT). Van con las mismas claves que las demás, que la pregunta
2.48 admite (las 16 y 14 de «anteriores a la inclusión» son para mandar un resumen), y con el periodo de su 303, que entonces era de un trimestre.

## Un 303 cada mes, o cada trimestre

Con el SII no se presentan el 390 ni el 347: el resumen del año va en la página 04 del último 303 (`cuentas.por_el_sii`). El 303 es mensual
(art. 71.3 del Reglamento del IVA; plazo, art. 71.4: el 30 del mes siguiente, el de enero hasta el final de febrero, el de diciembre hasta el 30
de enero) para las grandes empresas, los grupos y la devolución mensual; quien lleva el SII por opción sigue con el de cada trimestre
(pregunta 1.6 de la AEAT). Lo dice `apuntes.cada_mes` con «Por qué se lleva el SII»: `datos["mensual"]` es el mes desde el que se hace así.

`trimestre.mensuales_303` hace un 303 por mes desde ese (los meses de antes, por trimestre), con lo que queda a compensar pasando de un mes a otro y
la regularización de la prorrata en diciembre; cada línea va al mes de su fecha (en los gastos, el de su registro). La pantalla del trimestre
enseña los tres, el resumen da el plazo de cada uno y `ficheros_aeat` escribe `trimestres/<año>_<mes>_303.txt`: periodo «01» a «12», REDEME
(nota 5), gasolinas «2» del 02 en adelante (nota 8), exonerado del 390 en el último periodo (notas 3 y 4) con la página 04 (actividad,
epígrafe, territorio común 100 % y volumen de operaciones del 390). El de cada trimestre lleva la marca de acogido voluntariamente. El 130
sigue siendo trimestral.

El 303 de cada mes se marca como presentado por separado (`cuentas.presentar_mes`, en `.facturas/meses-303.json` con las líneas que
llevaba; las escritas a mano, por número, fecha y tipo, no por su fila): lo que entró en un mes presentado se queda en él; una compra
que llega tarde a un mes presentado va al primero abierto (se puede deducir después, art. 99.Tres de la Ley del IVA); una venta de un
mes presentado se queda en su mes y, como siempre que un mes presentado cambia, se avisa. Marcar el trimestre marca
sus meses. Con el criterio de caja, las informativas 62-63 y 74-75 de cada mes salen de sus facturas.

En el registro de devolución mensual lo negativo de un mes no pasa al siguiente (se da por pedida su devolución): el fichero de ese mes
solo se hace «a devolver», con la cuenta (`validar … --devolver IBAN`); sin ella no se hace, y se dice. Lo que quedó a compensar en los
trimestres de antes de entrar en el registro se pide con el primer mes.

## Pantalla

`/sii` (en «Impuestos»): lo pendiente del año, con su plazo y lo que no se puede mandar, «Enviar lo pendiente a la AEAT» con el
certificado desbloqueado en «Emitir» y lo último que respondió la AEAT.

## Probado contra la AEAT

Entorno de pruebas, 20-dic-2026, con el certificado y el NIF reales (carpeta `~/.local/share/facturas/pruebas-sii`, copia de
`pruebas-spfe`): 8 altas de expedidas en un envío (F1 a la AEAT, rectificativa R1, F1 con retención, F2 de la ventanilla única con clave 17
y no sujeta por localización), alta de una recibida con dos tipos de IVA, su modificación (A1, otra cuota deducible) y su baja. Todo
«Correcto», con el CSV de cada envío apuntado. Después, la misma recibida otra vez: el alta da 3000 («Factura duplicada»: la AEAT guarda la dada de baja como
anulada) y la modificación (A1) la recupera, «Correcto». Desde entonces, lo dado de baja que vuelve va directamente como modificación. Con el criterio de caja activado en esa carpeta: 7 modificaciones a la
clave 07 (una factura con una línea exenta, con la 07 principal y la 01 adicional: al revés da 1250) y sus 6 cobros, «Correcto». La contraseña del certificado se pide en un terminal: con `!` en Claude Code no se puede.

## Lo que falta

- Una factura que entra en el programa después del día 15 del mes siguiente al de su fecha se sigue deduciendo en el mes de su fecha
  si ese 303 no está presentado, y el SII la dará por registrada fuera de plazo: falta decidir si debe pasar al mes en que se registra.
- En el registro de devolución mensual, elegir «a compensar» en un mes negativo (hoy se da siempre por pedida la devolución).
- Operaciones intracomunitarias (libro aparte) y consultas a la AEAT.
- Corregir un cobro o pago ya mandado, o quitar un bien del libro de bienes de inversión: a mano en la sede (el servicio de cobros solo
  da de alta).
