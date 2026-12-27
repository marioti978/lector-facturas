# Licencias de lo que usa el programa

Qué piezas de otros usa el programa, con qué licencia, y qué hay que entregar al venderlo. No es asesoría jurídica. Antes de la primera
venta, conviene que lo repase alguien que sepa de licencias, sobre todo si un instalador va a llevar los programas de fuera dentro.

## Bibliotecas de Python

Son las de `requirements.txt` y las que estas piden. La lista, con versión, licencia y web, sale de lo instalado; no se copia aquí a mano:

    .venv/bin/python scripts/licencias.py                 la lista
    .venv/bin/python scripts/licencias.py --comprobar     falla si alguna no es permisiva (lo vigila también una prueba)
    .venv/bin/python scripts/licencias.py --avisos F      el fichero de avisos que va con el programa

Todas son permisivas (MIT, BSD, Apache-2.0, PSF-2.0): dejan vender el programa con código cerrado, siempre que se entregue su aviso de
copyright y el texto de la licencia. Eso es lo que escribe `--avisos`, con los textos que trae cada paquete (también los de lo que
`anthropic` lleva dentro). Hay que sacarlo otra vez con cada versión que cambie las bibliotecas.

`anthropic` solo se usa para leer facturas con la API de Claude. `opentelemetry-api` viene con ella: es solo la interfaz, no manda nada
a ningún sitio (para mandar algo haría falta su SDK, que no está).

El script necesita `packaging`, que no va con el programa: está en el entorno de desarrollo porque lo pide pytest.

## Programas de fuera

El programa los ejecuta como órdenes aparte, sin enlazarse con ellos. En Linux y en Mac los instala quien lo usa (`python -m facturas comprobar` dice cuáles
faltan y cómo instalarlos). **El instalador de Windows lleva dentro Python, poppler y OpenSSL** (`scripts/instalador_windows.py`), con sus licencias en la
carpeta «licencias»; los demás no van. Licencias según los paquetes de Debian (`/usr/share/doc/<paquete>/copyright`):

| Programa | Para qué | Licencia |
|---|---|---|
| poppler (`pdftotext`, `pdftoppm`, `pdfdetach`…) | Sacar texto e imágenes de los PDF y la factura electrónica que llevan dentro | GPL-2 o GPL-3 (partes BSD y Apache) |
| Tesseract y su idioma español | Leer escaneos (OCR) | Apache-2.0 |
| ImageMagick (`convert`; en Windows, `magick`) | Preparar las imágenes de los escaneos | Licencia de ImageMagick (del estilo de Apache-2.0) |
| OpenSSL (`openssl`) | Abrir el certificado del negocio y firmar las facturas en Facturae | Apache-2.0 (desde la versión 3) |
| Python | Ejecutar el programa | PSF-2.0 |

La GPL de poppler no alcanza al código del programa, que solo lo ejecuta. Pero **quien entrega un instalador que lo lleva dentro** tiene que dar con él su licencia
y su código fuente, o una oferta escrita de darlo. El de Windows lleva la licencia y un `FUENTE.txt` que dice de dónde se ha sacado (la web de poppler y la de su
compilación para Windows): si con eso basta para venderlo, que lo diga quien sepa de licencias antes de la primera venta.

## Lo que va dentro y no es código

- **Datos sacados de normas y de la AEAT**: tablas de módulos (Órdenes del BOE), diseños de registro de los modelos, epígrafes del IAE,
  esquemas XSD de VERI*FACTU, de Facturae, de la SPFE y del depósito de cuentas. Las normas no tienen derechos de autor (art. 13 de la
  Ley de Propiedad Intelectual). La información de la AEAT, del Ministerio y del ICAC es información pública que se puede reutilizar
  (Ley 37/2007) citando la fuente y sin cambiar su sentido.
- **Esquemas de UBL 2.5** (`docs/spfe/ubl-2.5`, de OASIS): se pueden copiar y distribuir enteros con su aviso de derechos de OASIS, que
  llevan dentro; no se cambian.
- **Letra de los PDF**: Helvetica, una de las 14 fuentes básicas de PDF. No va dentro del fichero: la pone el lector de PDF.
- **El icono y las pantallas**: hechos para este programa.

## La licencia del propio programa

Sin licencia: todos los derechos reservados. El código se publica solo para
consulta; no se permite reutilizarlo, modificarlo ni redistribuirlo sin permiso
expreso del autor.
