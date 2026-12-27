# Instalar el programa

En Windows, con el instalador (debajo). En Linux y macOS, y para desarrollar, a mano («Pasos»): probado desde cero el 19-dic-2026 en Linux
(Debian), con un entorno aislado y la carpeta personal vacía, y con Python 3.11 y 3.14. En macOS no se ha probado: `comprobar` dice qué
instalar, pero sin haberlo visto funcionar.

## En Windows: el instalador

`.venv/bin/python scripts/instalador_windows.py` (en Linux, con NSIS: `sudo apt install nsis`) hace `Asiento-<versión>-instalar.exe`
en `~/.cache/facturas/instalador`. Lleva dentro Python 3.14 embebido, las bibliotecas para Windows en las mismas versiones que aquí,
poppler y OpenSSL, los avisos de sus licencias y los documentos a los que manda la ayuda; lo descargado se comprueba con su huella. Se instala sin permisos de administrador en
`%LOCALAPPDATA%\Programs\Asiento`, con icono en el escritorio y en el menú Inicio («Asiento», que abre la puerta en el navegador; la
ventana minimizada cierra el programa) y desinstalador en «Aplicaciones». Lo del ordenador (`FACTURAS_MAQUINA`) va a
`%LOCALAPPDATA%\Asiento`. Tesseract no va dentro (opcional). Sin `--con-productor` no lleva `productor.json` y no emite.
Probado el 20-dic-2026 en Windows Server 2022 (máquina virtual): instalar sin preguntas, `comprobar`, `version`,
`ejemplo`, `trimestre`, la puerta desde el icono, abrir un cliente y ver las páginas de un PDF, y desinstalar (los datos del cliente
se quedan).
Probada la 0.3 el 24-dic-2026 en el mismo: lo anterior, abrirlo dos veces, añadir y leer facturas, un Excel cogido por otro programa, el acceso desde el móvil,
actualizar y desinstalar con el programa abierto (pide cerrarlo) y las comprobaciones al azar (`medicion.azar`), también emitir, con un productor inventado: los
registros, las Facturae, los UBL y los TicketBAI firmados allí valen aquí con xmllint y xmlsec1. Y el mismo día en Windows 11 (26H2, en español, sin red, con
una usuaria «Begoña Muñoz» sin elevar y los datos en «Documentos»): con sus ventanas, por Edge y leyendo escaneos con Tesseract 5.5.6. SmartScreen avisa, por no
estar firmado. Ese día también la 1.0, en la misma máquina e instalada encima de la 0.3: lo anterior, abrir una carpeta hecha con la 0.3 (guarda antes una copia), los negocios
inventados y el despacho que los lleva, un .p12 con el cifrado de antes y otro con el de ahora, y otra vez el azar. Falta Windows 10 y enviar a la AEAT desde Windows. La máquina de Windows 11 y su mando, en `~/.cache/facturas/windows11` (`arrancar.sh`, `w.py`).

## Lo que hace falta

- **Python 3.11 o más nuevo.**
- **poppler** (`pdftotext`, `pdftoppm`), imprescindible: el texto y las páginas de las facturas en PDF.
- Opcionales. Sin ellos el programa funciona y solo deja de hacer lo suyo:
  - **Tesseract con el idioma español**: leer escaneos y fotos. Sin él, se quedan en blanco para escribirlos («Facturas» lo dice). En Windows se
    encuentra donde lo deja su instalador, aunque no esté en el PATH.
  - **ImageMagick**: preparar las fotos. Sin él, las páginas de los PDF se ven igual, algo más despacio, y las fotos se enseñan y se leen tal cual (algo
    peor); las HEIC de un iPhone y las TIFF no se pueden enseñar.
  - **pdfdetach** (va con poppler): la factura electrónica que llevan dentro algunos PDF. Sin él, esos PDF se leen como los demás.
  - **OpenSSL** (`openssl`; en Linux suele estar): abrir el certificado del negocio (.p12 o .pfx), que hace falta para mandar las facturas a la AEAT, y
    firmarlas en Facturae.
  - **Ollama** con un modelo que vea imágenes (`ollama pull qwen3.5:4b`), para `leer --local`: lee más formatos y mejor las fotos, sin la API. Sin él
    las facturas se leen igual con lo que dice su texto (`leer --sin-modelo`, `facturas/reconocer.py`), y lo que no está claro lo escribe una persona. Con una
    tarjeta gráfica de 8 GB tarda unos segundos por factura; sin tarjeta, mucho más.
    El modelo también se descarga desde la pantalla («Facturas» > «Descargarlo») si Ollama está abierto.

En Debian o Ubuntu:

    sudo apt install python3 python3-venv poppler-utils tesseract-ocr tesseract-ocr-spa imagemagick openssl

## Pasos

    cd facturas                                   # la carpeta del programa
    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python -m facturas comprobar        # qué falta y cómo instalarlo
    .venv/bin/python -m facturas                  # abre la puerta del programa en el navegador

Para probarlo sin datos de verdad: en la puerta, «Verlo con datos inventados», o `.venv/bin/python -m facturas ejemplo <carpeta>`, que crea un cliente con unas
pocas facturas inventadas (con `--negocio bar`, un negocio entero con todo el año).

## Lo que va con el programa al venderlo

- `facturas/productor.json`, con el nombre, el NIF y la dirección de quien fabrica el programa y la declaración responsable suscrita.
  No está en git: lo escribe la orden `declaracion`. Sin él no se puede emitir, ni siquiera en el entorno de pruebas de la AEAT.
- Los avisos de terceros (`scripts/licencias.py --avisos`; ver `docs/licencias.md`).

## Dónde guarda las cosas

Ver `docs/datos-y-privacidad.md`.
