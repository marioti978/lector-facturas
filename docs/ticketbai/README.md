# TicketBAI en este programa

Gipuzkoa, por ahora. `facturas/ticketbai.py` saca de cada factura emitida su fichero de alta TicketBAI 1.2, firmado y encadenado, con su
código TicketBAI y su QR (`python -m facturas emitidas <carpeta> ticketbai --licencia L`).

## De dónde sale cada cosa

Sede de la Hacienda Foral de Gipuzkoa, «TicketBAI > Documentación y normativa», descargado el 2026-12-20:

| Qué | Documento | Cómo se comprueba |
|---|---|---|
| Fichero de alta y de anulación | `ticketbaiv1-2-2.xsd`, `anula_ticketbaiv1-2-2.xsd` y sus ejemplos (en esta carpeta; `xmldsig-core-schema.xsd`, la copia local) | Los ficheros validan con `xmllint`, y también el ejemplo firmado oficial |
| Firma | Orden Foral 521/2020, anexo III: XAdES-EPES enveloped, política `https://www.gipuzkoa.eus/ticketbai/sinadura` y su huella (la de los ejemplos oficiales) | `xmlsec1 --verify` |
| Código TicketBAI y QR | Anexo V: 39 caracteres con CRC-8 (polinomio 0x07) y la dirección de comprobación con su `cr` | Los tres ejemplos del anexo |
| Envío | Anexo IV y «Guía de entorno de pruebas»: REST con certificado de cliente, `Content-Type: application/xml;charset=UTF-8` | Sin probar: falta la licencia |

## Lo que falta

- **La LicenciaTBAI de pruebas.** La da la Hacienda Foral a quien la pide por correo a ticketbaikontsultak@gipuzkoa.eus («Solicitud de
  participación en la fase de pruebas TicketBAI», con el nombre y el NIF de quien fabrica el programa, el nombre del software y un
  contacto). Con ella, mandar los ficheros al entorno de pruebas y ver sus respuestas.
- Emitir con TicketBAI en lugar de VERI*FACTU: el territorio en «Datos para emitir», el registro de cada factura al emitirla (con su hora
  y la cadena guardadas), su envío y el código y el QR en el PDF. Hoy los ficheros se sacan aparte para probarlos.
- Anulación, Zuzendu (subsanar o modificar) y la declaración de alta en el Registro de Software TicketBAI.
- Álava (su política de firma, QR y servicio), Bizkaia (Batuz: LROE, modelo 140) y Navarra.
