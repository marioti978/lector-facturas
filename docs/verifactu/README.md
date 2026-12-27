# VERI*FACTU en este programa

Emitir facturas (`facturas/emitir.py`, pantalla `/emitir`) genera por cada factura un registro de alta, y por cada anulación uno de
anulación, encadenados con su huella, y la factura en PDF con el QR. Solo la modalidad VERI*FACTU: cada registro se envía a la AEAT,
así que no hace falta firmarlos ni llevar registro de eventos.

## De dónde sale cada cosa

Documentos de la sede de la AEAT (área de desarrolladores), descargados el 2026-12-17:

| Qué | Documento | Cómo se comprueba |
|---|---|---|
| Huella | «Detalle de las especificaciones técnicas para generación de la huella o hash», v0.1.2 | Sus tres ejemplos, en `tests/test_emitir.py` |
| QR | «Detalle de las especificaciones técnicas del código QR», v0.5.0 | Su ejemplo de URL; el QR del PDF se lee con `zbarimg` |
| Registros y envío | `SuministroLR.xsd`, `SuministroInformacion.xsd`, `RespuestaSuministro.xsd` (en esta carpeta) | El lote valida contra el esquema con `xmllint` |

`xmldsig-core-schema.xsd` es el del W3C, copiado para validar sin red; en `SuministroInformacion.xsd` se ha cambiado solo su
`schemaLocation` para que apunte a la copia.

## Lo que hace cuando algo no va como siempre

- **Un envío cada vez.** La pantalla (que envía sola) y la orden `emitidas … enviar` pueden coincidir sobre la misma carpeta. El envío
  va entre un cerrojo (`.facturas/envio-aeat.lock`): lo pendiente se lee con el cerrojo puesto, la orden abre el certificado (y pide su
  contraseña) antes de leerlo, y la respuesta solo se apunta en los registros que siguen «pendiente».
- **Lo que la AEAT ya tenía.** Si un envío se queda sin respuesta (se corta la red, o llega algo que no es XML) y se repite, la AEAT
  rechaza cada registro por duplicado y dice en `RegistroDuplicado/EstadoRegistroDuplicado` (`RespuestaSuministro.xsd`) cómo lo tiene
  guardado: «Correcta», «AceptadaConErrores» o «Anulada». Eso es lo que se apunta (con su error, si lo aceptó con errores), y solo en
  los registros que salieron en un envío sin respuesta; cualquier otro duplicado queda como rechazado, para que lo mire una persona.
- **Caracteres que un XML no admite** (los de control que se cuelan al pegar: el salto de línea de Word es U+000B): se quitan de los
  textos al escribir la factura y, de un registro que ya se guardó con ellos, al leerlo (la huella no depende de los textos). Un
  registro que aun así no se pueda leer es un problema más de la cadena, con su factura: no se envía nada hasta aclararlo.
- **Criterio de caja** («Datos del año», solo en el régimen general): lo que lleva IVA va con la clave de régimen 07 y la factura lleva
  la mención «Régimen especial del criterio de caja» (art. 6.1 del Reglamento de facturación) en el PDF, en Facturae (`LegalLiterals`) y
  en UBL (`cbc:Note`). Lo exento, lo no sujeto y la ventanilla única siguen con su clave.
- **Precios con el IVA dentro** (`con_iva`): la base sale de dividir y la cuota es lo que falta hasta lo escrito, a un céntimo como mucho de base × tipo (el servicio
  lo comprueba con 10 € de margen). Al rectificar todo lo que queda de un tipo de IVA, la cuota es la que quedaba: no se deja un céntimo suelto.
- **Lo que se pregunta antes de emitir** (`Emision.raro`): sin IVA a un cliente de aquí como si fuera de fuera, con IVA a una empresa de la UE, un total cero o negativo,
  devolver más de lo facturado o una rectificativa que cobra de más. Lo pregunta la pantalla; no lo impide.
- **Rectificar una factura hecha con otro programa** (`Emision.de_otro_programa`, `de_rectificativa_de_otro`): R1 (o R5, de un tique) por diferencias, con el número y el día de
  aquella en `IDFacturaRectificada`. La AEAT solo mira qué letras lleva el número en `IDFactura` (validaciones, versión 1.2.2, 3.1.3.1): el de otro programa va como es.
- **De dónde sale una factura.** La que sale de un presupuesto, de una factura que se repite o de unos honorarios lo guarda con ella
  (`origen`; no va al registro): mientras no se anule, no se emite otra con el mismo origen, aunque se vuelva a una copia de antes.
- **Anular** una factura con una rectificativa sin anular no se deja: primero la rectificativa.

## Lo que falta antes de usarlo de verdad

- **Entorno de pruebas de la AEAT: probado el 2026-12-17.** Un lote real (dos tiques, una rectificativa de un tique y la anulación del
  otro) volvió con el envío y los 4 registros «Correcto», sin ningún error: la AEAT calculó las mismas huellas. Se envía con
  `python -m facturas emitidas <carpeta> enviar --certificado certificado.p12` (o, en PEM, `--certificado cert.pem --clave clave.pem`; la
  contraseña se pide al enviar) o, en la pantalla «Emitir», desbloqueando el certificado: mientras el programa sigue abierto, lo pendiente se envía
  solo en cuanto se emite, respetando la espera que marca la AEAT entre envíos. La contraseña solo abre el certificado y se olvida. Aún sin probar contra la AEAT: rectificativas de facturas completas. El 19-12-2026, facturas completas con cliente español
(aceptada) y la anulación de altas rechazadas con `SinRegistroPrevio = S` (aceptadas).
- **Declaración responsable del productor** (art. 13 del RD 1007/2023 y art. 15 de la Orden HAC/1177/2024): el programa la redacta con
  el modelo de los ejemplos de la AEAT (v0.5.1) y la enseña en `/declaracion`; la suscribe allí quien fabrica el programa, para cada
  versión. Sin suscribir, solo se emite en el entorno de pruebas.
- Lo que no lleva IVA dice por qué en cada línea: exenta (E1 a E6), no sujeta (N1 y N2) o con inversión del sujeto pasivo (S2). Los clientes de
  otros países se identifican con IDOtro.
- Inversión del sujeto pasivo (S2; art. 84.Uno.2.º de la Ley del IVA): solo en facturas completas a un cliente con NIF español (validación
  15.4), con TipoImpositivo y CuotaRepercutida a cero. Van en su propia serie (I2026-00001): la ley la exige para móviles, consolas,
  portátiles, tabletas y metales, y para lo demás la permite. La mención «inversión del sujeto pasivo» va en el PDF, en Facturae y en UBL,
  también en los servicios (N2) a una empresa de otro país de la UE (art. 6.1.m del Reglamento de facturación).
- Rectificativas solo por diferencias (tipo I); no por sustitución. Tampoco la que solo corrige los datos del cliente (art. 15.1 del Reglamento de facturación): se
  rectifica entera y se hace otra o, si aún no se le ha dado, se anula (preguntas frecuentes de la AEAT para desarrolladores, 16).
