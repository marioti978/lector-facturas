# Datos y privacidad

Para quien compra el programa (un despacho o un negocio). Explica qué datos guarda, dónde, qué sale del ordenador y a quién, cuánto
tiempo hay que guardarlos y cómo se entregan y se borran. Describe el programa tal como es. No es asesoría jurídica: el registro de
actividades, los contratos con los clientes y la información a los interesados los decide y redacta cada despacho.

## Dónde están los datos

Todo está en el ordenador donde se instala el programa. No hay servidor del fabricante ni cuenta en la nube.

| Qué | Dónde |
|---|---|
| Los datos de cada cliente: facturas tal como llegaron, la base de datos (SQLite), lo escrito a mano, bienes, banco, emitidas | La carpeta del cliente y su `.facturas/` |
| Lo preparado: libros, borradores de impuestos, contabilidad, ficheros para la sede | `trimestres/` dentro de la carpeta del cliente |
| Copias de los datos (una al día y antes de cada cambio grande; se guardan las últimas y la primera de cada día, hasta un tope) | `.facturas/copias/` del cliente |
| Los ficheros de datos que se estropearon y se recuperaron de una copia (no se borran solos; no van en la entrega) | `.facturas/estropeado/` del cliente |
| La lista de clientes del despacho, sus usuarios, lo que se cobra a cada cliente (con su IBAN y su mandato, si está domiciliado) y el registro de lo que se hace (quién, qué y de qué cliente, sin importes) | `~/.config/facturas/` (o donde diga `--despacho`) |
| Lo que la primera página dice de cada cliente (su próximo plazo, con su importe, y lo que hay que mirar), para no calcularlo cada vez; se borra al quitar al cliente | `tablero/`, al lado |
| Las remesas para el banco del despacho (nombre, IBAN e importe de cada cliente domiciliado) | `remesas/`, en la carpeta del propio despacho |
| Cómo quedó esa lista cada uno de los últimos días en que cambió, por si se estropea | `despacho-copias/`, al lado |
| Las últimas carpetas abiertas (carpeta y nombre), los NIF que emiten facturas en este ordenador y el registro de fallos | `~/.local/state/facturas/` (o `FACTURAS_MAQUINA`) |
| Quién entró la última vez (su clave en el despacho) y cómo se quiere ver el programa: el nivel, el tamaño y el aspecto | El navegador, un año (cookies de 127.0.0.1) |
| La factura que se está escribiendo en «Emitir» y no se ha emitido, con su cliente | La pestaña del navegador, hasta que se emite, se borra o se cierra |
| Las hojas de una factura que se está fotografiando desde el móvil | El navegador del móvil: se quitan al mandarlas o al cancelar. Si se dejan a medias, en el portal, al día siguiente; con «Desde el móvil» van cifradas con una clave que se pierde al cerrar la pestaña |

Los ficheros de datos solo los puede leer el usuario del sistema que usa el programa (permisos 0600 y carpetas 0700). Mientras está abierto,
su pantalla contesta a lo que se le pide desde este mismo ordenador, sin contraseña: no lo dejes abierto en uno que usen a la vez otras
personas con su propia cuenta (un servidor de escritorios remotos). El registro de
fallos sirve para soporte y nunca lleva el mensaje del error, valores, nombres ni carpetas de clientes: solo la versión, dónde falló y el
tipo de error. Se ve con `python -m facturas fallos`.

Del 190 hace falta de cada empleado lo que comunicó en su modelo 145: año de nacimiento, situación familiar, NIF del cónyuge, hijos y
mayores a su cargo y, si la tiene, su discapacidad, que es un dato de salud (art. 9 del RGPD). Se escribe en «Año», se guarda solo en la
carpeta del cliente (`.facturas/terceros.json`, por años) y solo sale en el fichero del 190, que presenta una persona. El agente de IA no
lo ve: de cada uno solo se le dice cuántos datos faltan. De la renta, tampoco los de salud ni cuándo nacieron los hijos: solo los importes.

El programa no manda estadísticas de uso ni nada al fabricante.

Del certificado del negocio solo se apunta dónde está (en «Emitir», «Datos para emitir»). Mientras se usa, lo que lleva dentro pasa por una carpeta temporal que solo puede leer quien
usa el programa, con la clave cifrada con su misma contraseña, que no se guarda.

## Qué sale del ordenador

Solo sale lo que pide una persona, a quien ella elige:

| Cuándo | A quién | Qué |
|---|---|---|
| `leer --tope`, o «Con Claude…» en «Facturas» (leer facturas con la API) | Anthropic (API de Claude), con la clave del propio despacho | La factura (el PDF o su imagen) y su texto, con el nombre del cliente. Tiene coste por factura. No se mandan las que se leen bien sin ella |
| Emitir con VERI*FACTU en producción | AEAT | Los registros de facturación que exige la ley, con el certificado del negocio |
| Al desbloquear el certificado, y cada hora mientras está desbloqueado | AEAT (página de cotejo) | Nada: solo se pregunta la hora |
| Quien lleva el SII, al enviar desde su pantalla o con `sii … enviar` | AEAT, con el certificado del negocio | Las facturas emitidas y recibidas: con quién, fecha, número e importes; en el criterio de caja, también sus cobros y sus pagos |
| `validar` (comprobar los ficheros del trimestre) | AEAT (entorno de pruebas) | El fichero del modelo: NIF, nombre e importes |
| SPFE (factura electrónica entre empresas): validar, enviar, cobro, impago, anular; y, de las que te llegan, buscarlas, descargarlas y decir si se pagan o se rechazan | AEAT (de momento, solo su entorno de pruebas), con el certificado del negocio | La factura entera en UBL (cliente, líneas e importes) o lo que se comunica de ella |
| El agente de IA del contable (MCP) | El proveedor de IA que elija el despacho | Lo que el agente consulte: facturas, cuentas e impuestos de los clientes que le deje ver |
| El portal del cliente, si se pone en Internet | El cliente, con su enlace secreto | Lo que se le pide, sus subidas y sus próximos impuestos |
| «Desde el móvil», mientras está abierto | Nadie de fuera: el móvil, en la misma wifi, manda al ordenador | Las fotos, cifradas con la clave del código QR. De aquí al móvil solo va la página para mandarlas |

Antes de leer facturas con la API o de conectar un agente, el despacho tiene que comprobar que puede hacerlo con los datos de sus
clientes: es otra empresa que los trata por su cuenta (art. 28 del RGPD). Las condiciones de Anthropic y del proveedor del agente son
las suyas y conviene leerlas. Sin la API, las facturas electrónicas y lo escrito a mano funcionan igual, y las facturas en PDF o en foto se leen en el
mismo ordenador, sin que salga nada: con lo que dice su texto (`leer --sin-modelo`, sin instalar nada) o con un modelo de Ollama (`leer --local`, en 127.0.0.1),
más lento que la API y algo peor con los escaneos. Lo que pasa solo se comprueba igual, y lo que no cuadra lo revisa una persona.

## Quién es responsable

- Los datos de cada negocio son suyos: el negocio es responsable de ellos, y el despacho que le lleva las cuentas los trata por encargo
  suyo.
- Con el programa instalado en el ordenador del despacho, el fabricante no ve ni guarda ningún dato. Si un día se ofrece en la nube, el
  fabricante pasará a tratarlos por encargo del despacho y hará falta un contrato de encargado del tratamiento.

## Cuánto tiempo se guardan

El Código de Comercio (art. 30) manda guardar libros, documentos y justificantes seis años desde el último asiento, también después de
cerrar el negocio. El programa calcula el plazo de cada cliente: el 31 de diciembre de seis años después del último año con algo apuntado
(facturas, emitidas, banco, lo escrito a mano o la amortización de un bien). Lo enseña en «Inicio» > «Entregar los datos».

Lo que alarga el plazo y el programa no puede medir se avisa. En una sociedad con bases imponibles negativas, Hacienda puede comprobarlas
durante diez años (art. 66 bis.2 de la Ley General Tributaria y 26.5 de la Ley del Impuesto sobre Sociedades). Pasado ese plazo hay que
acreditarlas con la liquidación y la contabilidad depositada.

## Entregar los datos de un cliente

En «Inicio» > «Entregar los datos», o con `python -m facturas entregar <carpeta> <fichero.zip>`. Se hace un ZIP con:

- las facturas, los extractos y los demás ficheros, tal como llegaron;
- la base de datos y lo escrito a mano. Con la carpeta entera, el programa abre al cliente tal como estaba;
- los libros registro de cada año, en Excel, y cada tabla de la base en CSV (separado por «;»), para abrirlos con cualquier programa;
- lo preparado (libros, borradores, contabilidad);
- un `LEEME.txt` con qué es cada cosa y hasta cuándo hay que guardarlo (con otro nombre si el cliente ya tiene uno que se llame así).

No lleva las copias internas. El ZIP va fuera de la carpeta del cliente (desde la pantalla, junto a ella). Cada entrega queda apuntada
con la fecha, la huella SHA-256 del ZIP y una huella de los datos de ese momento.

## Borrar un cliente

Solo con `python -m facturas borrar <carpeta>`, en un terminal y escribiendo el nombre del cliente para confirmarlo. La pantalla, el agente
y Claude no lo hacen. Se borra la carpeta entera, y el cliente sale de la lista del despacho y de los últimos abiertos. Solo se puede si:

- ya pasó el plazo de conservación, **o**
- se le entregaron los datos y nada ha cambiado desde la última entrega (rehacer lo preparado en `trimestres/` no cuenta como cambio).

Y nunca si:

- hay registros VERI*FACTU sin enviar a la AEAT;
- la carpeta lleva otras carpetas que no son del programa, porque entonces no parece solo de ese cliente.

Lo que queda después: en el registro del despacho, las líneas de lo que se hizo con ese cliente (sin importes); en este ordenador, su NIF
en la lista de quienes han emitido facturas aquí (la usa el registro VERI*FACTU para decir si la instalación lleva varios obligados).
Las copias de seguridad de fuera del ordenador son cosa de quien las haga.
