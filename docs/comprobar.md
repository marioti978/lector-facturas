# Cómo saber que funciona

Una orden lo mira todo y dice «bien» o «MAL» de cada cosa, con la orden que lo enseña entero:

```
.venv/bin/python -m medicion.todo
```

`--sin-pruebas` se salta las del programa, que son las que más tardan. Lo que compara con datos de verdad solo sale en el ordenador que los tiene.

| Qué mira | Con qué lo compara | Suelta |
|---|---|---|
| Las pruebas del programa | Lo que tiene que hacer cada pieza | `.venv/bin/python -m pytest -q` |
| Negocios calculados a mano, uno por tipo de cliente | La cuenta hecha a mano, con su artículo (`tests/casos/*/CALCULO.md`) | `.venv/bin/python -m medicion.casos` |
| Lo presentado con Tugesto, traído por la pantalla | Los justificantes de Hacienda: 303, 130, 390 y 347, y la cuenta de resultados | `.venv/bin/python -m medicion.traido --ver` |
| Facturas de verdad leídas sin modelo | Lo que se registró de cada una: ninguna mal leída puede pasar sola | `.venv/bin/python -m medicion.medir reglas --modelo reglas` |
| Negocios inventados al azar, otros cada día | Consigo mismos: el 303, el 390, los libros, el SII, el banco y la contabilidad tienen que decir lo mismo | `.venv/bin/python -m medicion.azar negocios 0 50` |

Lo que no sale igual que en Tugesto está escrito con su porqué en `medicion/traido.py` (`PORQUES`). Si aparece algo nuevo o cambia una de esas cifras, la orden acaba mal: o es un error
del programa, o hay que entenderlo y darlo por bueno con `--guardar`.

Las pantallas se miran aparte, en un navegador (con el `python3` del sistema, que tiene Playwright): `python3 scripts/comprobar_niveles.py`, lo que se ve y cómo se dice en cada
nivel; `python3 scripts/azar_pantallas.py mirar 0 4`, negocios inventados; y `python3 scripts/capturas_perfiles.py CARPETA`, una captura de cada una, con sus errores.

También aparte, porque salen a Internet: los ficheros de los modelos, por el servicio de pruebas de la AEAT (`scripts/servalidos.py`, laborables de 8 a 15 h), y los libros, por su validador
público (`scripts/validar_libros_aeat.py`). Ninguno presenta nada.

## Un trimestre en paralelo

La prueba que de verdad da confianza es llevar un trimestre con los dos programas y presentar solo uno:

1. Al cerrar el trimestre en Tugesto, sacar sus libros registro (el del IVA y el del IRPF) y dejarlos con los justificantes de los trimestres de antes en «Venir de otro programa»,
   en una carpeta nueva.
2. Mirar cada aviso: los que salen al traerlo son cosas que no encajan en lo que ya se presentó.
3. En «Trimestre», «Preparar los Excel» y comparar el resultado de cada modelo con el borrador de Tugesto. Si alguno no es igual, pulsar la casilla: enseña las facturas que la forman.
4. `.venv/bin/python -m facturas validar <carpeta> 4T2026` pasa los ficheros por el servicio de pruebas de la AEAT.
5. Presentar una sola vez, con el que se quiera, y marcarlo como presentado.
