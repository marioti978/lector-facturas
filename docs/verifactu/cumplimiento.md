# Revisión de cumplimiento VERI*FACTU

Hecha el 2026-12-18 con el texto consolidado del RD 1007/2023 (RRSIF) y la Orden HAC/1177/2024 (OM) del BOE, leídos ese día. No se
pudo leer la documentación técnica de la sede de la AEAT (validaciones, errores, documento del QR, preguntas frecuentes): queda
pendiente. Solo modalidad VERI*FACTU: no aplican la firma de registros, el registro de eventos ni la conservación y exportación dentro
del programa (OM art. 3).

## Ya se cumple

| Requisito | Norma | Dónde |
|---|---|---|
| Registro de alta generado con la factura, en la misma transacción | RRSIF 9 | `emitir.py` |
| Corrección siempre con registro nuevo; la base impide cambiar o borrar | RRSIF 8.2.a | disparadores en `preparar_db` |
| Huella SHA-256 con los campos de la orden; probada con los ejemplos de la AEAT | OM 13 | `verifactu.py` |
| Encadenamiento, primer registro, una cadena por obligado | OM 7.a-d | `_encadenamiento`, una carpeta por obligado |
| Fecha, hora y huso de generación | OM 7.e, 7.g | `vf.ahora()` |
| Subsanación tras rechazo (S, X o S, S) | anexo OM, L17 | `Emision.corregir` |
| Control de flujo: TiempoEsperaEnvio y máximo de 1.000 | OM 16.2 | `Enviador`, `MAXIMO_ENVIO` |
| Estado de cada registro en la respuesta | OM 16.3, 16.5 | `Emision.enviar` |
| Aviso de registros sin enviar, con cuántos | OM 16.4 | pantalla «Emitir» y trimestre |
| QR de 35 mm, nivel M, con la URL de cotejo; también en simplificadas | OM 20, 21 | `documento()` |
| Leyenda «VERI*FACTU» bien visible | OM 20.1.b | `documento()` |
| Importes en euros | RRSIF 10.2 | |

## Falta o hay que cambiar

1. **Remisión instantánea (RRSIF 16.1).** Hoy se puede emitir con el certificado bloqueado y el registro espera; así salió el aviso 2004
   del 18-dic. En producción, no emitir sin el certificado desbloqueado, y enviar en el momento.
2. **Incidencias (OM 16.4).** Lo que sale tarde por una incidencia técnica va con `Incidencia = S` en la cabecera, y hay que guardar
   el rastro de cada intento fallido (cuándo y por qué) por si la AEAT pide justificarlo.
3. **Fecha de expedición y de operación (RRSIF 9 y 10.1.e).** Hoy se puede poner una fecha de expedición pasada, que choca con generar
   el registro al expedir. La de expedición será la del día; si la operación fue otro día, va en `FechaOperacion`.
4. **IVA al 0 % (RRSIF 10.1.k-n).** Hoy toda línea al 0 % sale como exenta por el art. 20 (E1). Hay que elegir la causa: exenta (E1 a
   E6) o no sujeta (N1, N2), que va en otro campo.
5. **Anular lo que la AEAT no tiene (anexo OM).** Si el alta fue rechazada, la anulación lleva `SinRegistroPrevio = S`.
6. **IndicadorMultiplesOT (anexo OM, bloque 2.6).** Lo tiene que calcular el programa, no venir fijo: «S» si la instalación lleva más de
   un obligado. Hoy va siempre «N».
7. **Declaración responsable (RRSIF 13, OM 15).** El título exacto es «DECLARACIÓN RESPONSABLE DEL SISTEMA INFORMÁTICO DE FACTURACIÓN»;
   tiene que poder descargarse (para darla al cliente al comprar y después); y los datos del productor y la suscripción son del
   programa, no de cada cliente: hoy se escriben en los ajustes de cada carpeta y un cliente podría cambiarlos.
8. **Hora exacta (OM 7.e).** Error máximo de un minuto: depende del reloj del equipo. Avisar si se aleja de la hora de la AEAT.

### Hecho el 2026-12-18

1. En producción no se emite, anula ni corrige sin el certificado desbloqueado, y el registro sale en el momento (`Enviador.puede_registrar`,
   pantalla; en la orden `corregir`, hacen falta `--certificado` y `--clave`).
2. Lo que sale más de 240 s después de generarse lleva `RemisionVoluntaria/Incidencia = S`; cada intento de envío, también los fallidos,
   queda en la tabla `envios`, que no se cambia ni se borra (se ve en «Emitir» > «Envíos a la AEAT»).
3. La fecha de expedición es la de hoy; la de la operación, si es otra, va en `FechaOperacion`, en el PDF y decide el trimestre.
4. Las líneas al 0 % dicen la causa: E1 a E6 (`OperacionExenta`; E2 con `ClaveRegimen` 02) o N1, N2 (`CalificacionOperacion`), y el PDF
   la escribe. Las emitidas antes salieron como E1.
5. La anulación de una factura cuya alta no tiene la AEAT lleva `SinRegistroPrevio = S`.
6. `IndicadorMultiplesOT` = S si en este ordenador emite más de un NIF (`~/.local/state/facturas/obligados.json`).
7. Título exacto, PDF descargable (`/api/declaracion.pdf` y `declaracion --pdf`) y datos del productor y firma en el programa
   (`facturas/productor.json`), que solo cambia la orden `declaracion`. Cambiar los datos deja la declaración sin suscribir.
8. Se compara la hora con la cabecera `Date` de la AEAT al desbloquear y cada hora, y se avisa si pasa de un minuto. Solo aviso, no bloqueo:
   un servidor con la hora guardada en caché da desfases falsos (el BOE daba 52-59 s con el reloj bien).

Todo validado contra el XSD en las pruebas. En el entorno de pruebas de la AEAT, el 18-dic (CSV A-NVRZ8W64B29L7S): aceptadas una exportación
(E2, ClaveRegimen 02, FechaOperacion distinta de la de expedición) y una factura con líneas al 10 %, E1 y N1; la hora del equipo coincidía con la
de la AEAT. La AEAT de pruebas también aceptó un NIF-IVA francés bien formado que no existe en VIES: el 1239 del 17-dic venía de un dígito de
control mal, que el programa ya no deja pasar. Ese lote salió a los 239 s y fue sin marca de incidencia; un tique
enviado a los 291 s fue con `Incidencia = S` y también lo aceptó (CSV A-NRXCS7NCTF3E87). `SinRegistroPrevio`, probado el 19-12-2026 en el entorno de pruebas:
dos altas rechazadas (1239, NIF y nombre del cliente que no casan con el censo; 1289, exenta E5 a un cliente español) y sus
anulaciones con `SinRegistroPrevio = S`, aceptadas las dos (CSV A-GD5RNNBYRCL7DA). Ese día se cotejó el programa con las
validaciones v1.2.2 y las preguntas frecuentes v1.4 de la AEAT: lo que salió está en `docs/plan-mejoras.md` (D5.8).

### Hecho el 2026-12-19 (validaciones v1.2.2 y preguntas frecuentes v1.4 de la AEAT, leídas ese día)

1. País del cliente: solo los códigos del esquema (con otro, la AEAT rechaza el envío entero y todo se queda pendiente); «UK» se
   explica (GB); Irlanda del Norte (XI) va con su NIF-IVA, tipo 02 y sin país.
2. Exenta E5 solo en una factura completa a un cliente de otro país de la UE (validación 15.5.1, error 1289); E3, como la E2, con la
   clave 02 (15.5); fecha de la operación de hace más de 20 años y facturas de 100 millones o más (macrodato), no se emiten.
3. Claves de régimen: 20 en IVA simplificado, 08 en lo no sujeto por localización (N2) a un cliente de Canarias, Ceuta o Melilla
   (por su código postal; preguntas frecuentes 22 y 23).
4. Una anulación rechazada se puede repetir (con `RechazoPrevio = S` si la AEAT tiene el alta: anulación por rechazo, 9.2.2 del
   servicio web) y, mientras, la factura sigue contando. Lo aceptado (con errores o con un dato del cliente mal) se subsana con
   `Subsanacion = S` sin rechazo previo (preguntas frecuentes, 16).
5. De pruebas a producción no se pasa en una carpeta que ya ha emitido en pruebas (preguntas frecuentes 5 y 10): mezclaría numeración y
   cadena. Decidido por el usuario: para emitir de verdad, una carpeta que no haya emitido en pruebas.
6. `IndicadorMultiplesOT` = S si en este ordenador emite más de una carpeta, aunque sean del mismo NIF (preguntas frecuentes, 3).
7. La espera que pide la AEAT entre envíos se guarda en la carpeta: la respetan la pantalla, otra pantalla y la orden de terminal (antes,
   la orden no la recordaba de una vez para otra).
8. Las leyendas del QR, en 14 puntos, como lo más grande de la factura (especificación del QR v0.5.0).

Comprobado con las pruebas y contra el esquema (`xmllint`). Sin hacer: la marca de macrodato, F3 y rectificativas por sustitución,
rappels sin factura identificada, y comprobar antes de cada registro que la hora del anterior no pasa de la actual (la AEAT lo exige
siempre solo a los sistemas no VERI*FACTU).

### Hecho el 2026-12-22 (revisión de «emitir»)

1. También desde «Honorarios» hace falta en producción el certificado desbloqueado, y el registro sale en el momento. Las órdenes de
   terminal que emiten (`emitidas … repetir --todas` y `despacho honorarios emitir`) hacen lo mismo: en producción abren el certificado
   (piden su contraseña) antes de emitir y envían al acabar; sin certificado no emiten nada. En pruebas, lo emitido queda para enviar.
2. Un envío cada vez entre la pantalla y la orden de terminal (cerrojo `.facturas/envio-aeat.lock`; la orden abre el certificado antes
   de leer lo pendiente) y la respuesta solo se apunta en lo que sigue pendiente: el mismo registro no sale dos veces.
3. El rechazo por duplicado de un registro que ya había salido en un envío sin respuesta se apunta como dice la AEAT que lo tiene
   (`RegistroDuplicado/EstadoRegistroDuplicado`, en `RespuestaSuministro.xsd`), no como rechazado.
4. Los caracteres que un XML no admite no entran en los textos de la factura; un registro guardado con ellos se lee sin ellos (su
   huella no cambia) y uno que no se pueda leer es un problema más de la cadena.
5. Criterio de caja: clave de régimen 07 en lo que lleva IVA, y la mención en la factura (PDF, Facturae y UBL).
6. No se anula una factura con una rectificativa sin anular; la rectificativa de una rectificativa de simplificada es R5; el cliente
   de una venta por la ventanilla única se corrige como particular; Grecia, GR en el registro y EL en la ventanilla única y el 369.

Comprobado con las pruebas y contra el esquema (`xmllint`). Nada de esto se ha enviado a la AEAT, tampoco a su entorno de pruebas:
falta ver allí el rechazo por duplicado de verdad y un alta con la clave 07.

## No es obligatorio, pero lo pedirá un cliente

Factura sustitutiva de simplificadas (F3), rectificativa por sustitución (S), factura electrónica estructurada con la URL del QR (OM 20.2) y
protección de datos del producto (RRSIF 7.a).

## Fechas

- Productores: tenían que ofrecer el programa adaptado como mucho 9 meses después de la orden (hacia el 29-07-2025). Para venderlo hoy,
  tiene que cumplir ya.
- Usuarios: el RDL 43/2026 (BOE 25-11-2026) une sociedades y autónomos y lleva la obligación a 24 meses desde la Orden HAC/1028/2026
  (en vigor el 06-10-2026): hacia el 6-10-2028. La Diputación Permanente del Congreso lo convalidó el 22-12-2026 (por la prensa de ese día;
  falta ver el acuerdo en el BOE).
