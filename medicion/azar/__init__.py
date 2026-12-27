"""Negocios, facturas y extractos inventados al azar para buscar errores: en vez de un resultado calculado a mano, lo que se comprueba es que todo lo que
sale del programa diga lo mismo (los casos con sus cuentas hechas a mano son los de `medicion.casos`). La misma semilla da siempre el mismo.

    python -m medicion.azar negocios DESDE HASTA     un año entero: el 303, el 130 o el 131, el 390, los libros, el 347, el SII, la contabilidad y los ficheros
    python -m medicion.azar dos DESDE HASTA          dos años seguidos: lo que pasa de uno a otro y las facturas que llegan tarde
    python -m medicion.azar cierres DESDE HASTA      negocios que cierran a mitad de año: ni se deja algo sin declarar ni se pide después lo que no toca
    python -m medicion.azar corregir DESDE HASTA     lo presentado que cambia después: corregido por orden, es como haberlo presentado bien a la primera
    python -m medicion.azar lecturas DESDE HASTA     facturas mal leídas a propósito, y leídas sin modelo: ninguna que esté mal puede pasar sola
    python -m medicion.azar banco DESDE HASTA        el año del banco en trozos de cualquier formato: ni falta ni sobra nada, y lo que casa solo casa bien
    python -m medicion.azar emitir DESDE HASTA       lo emitido dice lo mismo en el registro, el PDF y su QR, la Facturae, el UBL y el TicketBAI
    python -m medicion.azar copias DESDE HASTA       volver a una copia lo deja todo como estaba, y la entrega de los datos lo lleva todo
    python -m medicion.azar estropear DESDE HASTA    carpetas con los datos rotos: se recuperan de sus copias, y si falta algo emitido se dice
    python -m medicion.azar teclado DESDE HASTA      casillas con cualquier cosa: la pantalla contesta, y se puede volver a abrir
    python -m medicion.azar entradas DESDE HASTA     lo mismo con lo que llega de fuera: el agente, el portal, los libros de otro programa y las facturas electrónicas

Con `--ver`, todo lo que no cuadra y entero; `--solo COMPROBACIÓN…`, solo esas; `--clase sociedad`, solo de esa clase; `--procesos N`. Acaba con 1 si algo no
cuadra. Para mirar una semilla: `montar SEMILLA CARPETA` deja hecha su carpeta, y se abre con `revisar`. En un navegador: `scripts/azar_pantallas.py`.
`libros DESDE HASTA CARPETA`: los libros de muchos, para `scripts/validar_libros_aeat.py`.

Nada de aquí es de nadie: nombres, NIF y facturas son inventados, y todo se hace en carpetas temporales."""
