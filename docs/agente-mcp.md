# El agente de IA del contable (MCP)

El despacho conecta su propio agente (Claude, ChatGPT, Copilot, Cursor… cualquiera que hable MCP) al programa. El agente consulta; las
decisiones con consecuencias las toma una persona en la pantalla.

## Montarlo

1. Dar de alta los clientes (cada uno con su carpeta de siempre):
   `python -m facturas despacho alta bar-ejemplo ~/clientes/bar-ejemplo` · `despacho ver` · `despacho tablero` · `despacho baja <clave>`.
   La lista va en `~/.config/facturas/despacho.json` (o `--despacho F`, o `FACTURAS_DESPACHO`). Sin terminal, lo mismo (y los usuarios del punto 3) en la
   primera página del programa, en «El despacho».
2. En el agente, un servidor MCP por stdio: `/ruta/facturas/.venv/bin/python -m facturas mcp`, con `PYTHONPATH=/ruta/facturas`
   (para que se encuentre el programa desde cualquier carpeta) y `--despacho F` si no es el de por defecto.
   En Claude Code, por ejemplo: `claude mcp add facturas -e PYTHONPATH=/ruta/facturas -- /ruta/facturas/.venv/bin/python -m facturas mcp`.
   En Windows, con el instalador, el programa y sus argumentos son `cmd` y `/c "%LOCALAPPDATA%\Programs\Asiento\Asiento.cmd" mcp`, con la ruta entera
   escrita (sin probar todavía con un agente en un Windows de verdad).
3. Si en el despacho trabaja más de una persona, dar de alta los usuarios (el primero, «titular»):
   `despacho usuario-alta eva --rol titular --nombre Eva` · `despacho usuario-alta ana --rol contable --clientes bar-uno,bar-dos` ·
   `despacho usuario-alta luis --rol consulta --clientes bar-dos` · `despacho usuarios` · `despacho usuario-baja <clave>`.
   Titular: todos los clientes y todo. Contable: sus clientes; consulta, su agente propone, decide propuestas y cambia. Consulta: sus
   clientes, solo mirar; su agente solo lee y no ve las herramientas de proponer. Con usuarios, cada agente se arranca con su persona
   (`mcp --usuario ana`) y la pantalla de un cliente del despacho se abre igual (`revisar <carpeta> --usuario ana`, o el usuario del
   sistema si coincide). Cada propuesta dice qué agente y de quién la propuso («agente:claude@ana») y qué persona la decidió.
   **En local esto identifica y ordena, pero no protege**: quien puede leer las carpetas, puede leerlas sin el programa. La protección
   de verdad (inicio de sesión) llega con la nube.
4. Lo que devuelve el programa sale hacia el proveedor de IA del agente. Eso lo decide y lo cubre el despacho (protección de datos).

## Qué puede hacer

Consultar (no cambia nada): `listar_clientes`, `tablero`, `resumen_cliente`, `para_decidir` (la misma cola que la pantalla «Para decidir»: lo que espera a una persona, con lo que se propone y por qué), `facturas` (por estado, con los motivos de las dudosas),
`texto_factura`, `banco_pendiente` (cargos y entradas sin explicar, con las facturas que podrían ser y qué parecen), `borrador_trimestre` (casillas de
303 (o 309), 130/131, 111, 115, 349 y 369 y, en el 4.º, lo principal del 390, avisos y si está presentado; con el SII o un 349 mensual sale uno por mes, con su «periodo») y
`explicar_casilla` (facturas y apuntes que forman la cifra; con varios meses, el que se pida en «periodo»; en una comunidad de
bienes hay un 130 por cada uno de los que la forman, y se dice de quién en «de»). Un 130 que no toca presentar lleva «no_se_presenta»
con el porqué: sus casillas son entonces lo ganado en el año, no lo que se paga. Si algo de lo ya presentado sale ahora distinto,
`borrador_trimestre` lo da en «por_corregir»: qué cambia, cómo se corrige (rectificativa, complementaria, fuera de plazo o pidiéndolo a
Hacienda), qué va antes y cuánto sale, y en «corregido» lo que ya se corrigió; corregirlo y marcarlo es de una persona. Lo que se presenta una vez
al año (390, 190, 180, 184, 347 y la renta; el 200 de una sociedad) y ya no diría lo mismo sale en `para_decidir` y en `cierre_anual`, y se cambia en «Año» (el 200, en
«Contabilidad»). Lo que venció y nadie ha
marcado como presentado sale el primero en `para_decidir` y `revision_cartera`; marcarlo es de una persona.

Proponer (fase B, hecha el 19-dic): `proponer_factura` (aprobar con los datos corregidos, o apartar) y `proponer_banco` (el cargo paga
estas facturas, qué es una entrada de dinero, o el cargo no lleva factura). Siempre con motivo. La propuesta queda **pendiente** en la
pantalla «Propuestas» de ese cliente: una persona ve qué cambia (antes → después), el motivo, los avisos, el agente y la conversación, y
la acepta o la rechaza con una nota. Al aceptar se hace con las mismas funciones que la pantalla; si lo propuesto ha cambiado entretanto,
la propuesta caduca y no se aplica. `propuestas` deja al agente ver qué se aceptó y qué se rechazó (con la nota) y `retirar_propuesta`
quitar las suyas. Una propuesta nueva sobre lo mismo sustituye a la anterior.

Portal (19-dic): `portal_cliente` da lo que se le ha pedido al cliente, lo que ha contestado y mandado, y lo que convendría pedirle; `proponer_peticion`
propone el texto de una petición. No se le pide nada hasta que una persona la acepta.

Libros (19-dic): `pendiente_libros` dice, de un año, qué proveedores no tienen tipo de gasto, qué facturas de bienes de inversión están
sin dar de alta y qué gastos sin factura hay ya (a mano y del banco); `proponer_libros` propone un gasto sin factura en un trimestre
(no en uno presentado; avisa si un sueldo va sin NIF), el tipo de gasto de un proveedor (avisa si hay trimestres presentados) o el alta
de un bien de inversión (si sale de una factura, el valor sin IVA se toma de ella y la factura pasa a ser bien de inversión para que no
cuente dos veces; de un vehículo o un inmueble, «identificador» es la matrícula o la referencia catastral que pide el libro de bienes de
inversión). Al aceptar se escribe lo mismo que en «Trimestre» o «Año», con versión nueva.

Cada llamada queda en `registro.jsonl`, junto a la lista del despacho: cuándo, qué agente, qué herramienta, de qué cliente y cómo acabó.
Sin importes ni datos de facturas. `python -m facturas despacho registro` lo enseña. Las propuestas, con todo su detalle, quedan en la
base de cada cliente.

Cartera y cierre (fase D4, 19-dic): `revision_cartera` da los clientes con algo que mirar, de lo más urgente a lo menos, cada alerta con su
gravedad (urgente, revisa, para_saber) y la pantalla donde se arregla (lo mismo que sale en el tablero y en la puerta del programa).
`renta` (20-dic) da la renta (modelo 100) de un autónomo: la actividad con sus casillas y una estimación de la cuota con lo escrito en
«Año» > «Renta»; solo consulta. De los datos personales no ve los de salud ni el detalle del mínimo personal y familiar, solo lo que suma.
`cierre_anual` da la lista del cierre de un año (trimestres presentados, si se puede seguir en módulos y qué habría salido en estimación
directa, facturas y banco revisados, tipos de gasto, bienes, avisos, 390,
347, 190 y 180, contabilidad y, en sociedades, 200, cuentas anuales, memoria, depósito y los plazos del Registro Mercantil, que van con estado
«saber»: aquí no se puede comprobar si están hechos). Es la misma lista que sale en «Contabilidad», en «Cerrar el año». `contabilidad` con
«comprobaciones» dice también lo que queda por mirar («pendiente»): que cuadre con los modelos no quiere decir que esté todo. `proponer_memoria` propone el texto entero de un apartado de
la memoria de una sociedad; al aceptarlo una persona se guarda como lo escrito en «Contabilidad» (caduca si el apartado cambia antes).

`cobros_pendientes` (22-dic) da las facturas que ha emitido el cliente y de las que le deben algo, con lo que falta y los días que llevan
vencidas; de cada una, «recuperar_iva» dice el IVA que se puede recuperar si no la pagan y entre qué días, o con qué factura se recuperó
ya (hacerla es de una persona, en «Emitir»). `banco_pendiente` dice de una entrada de dinero qué facturas emitidas puede cobrar, y `proponer_banco` con «entrada», clase
«cliente» y sus números en `facturas` lo propone.

`proponer_ajuste` propone un asiento de ajuste del año (fecha, concepto y líneas que cuadren, cuentas de los grupos 1 a 7; en una sociedad, con
«no_deduce» si no cuenta en su impuesto, como una multa) y
`proponer_dato` un dato de «Datos del año» de una lista cerrada (epígrafe, capital, constitución, cifra de negocios anterior, bases
negativas, plantilla…), comprobado como lo escrito en la pantalla; los dos caducan si eso cambia antes de decidir.

El año va en el parámetro `anio` (la API de los modelos no admite la ñ en los nombres de parámetro; el programa acepta también `año`).
Para probar un agente de verdad contra un despacho inventado: `python3 scripts/probar_agente.py CARPETA [--modelo sonnet] [--tope 2]`
(con `--sin-agente`, solo monta el despacho y comprueba el servidor).

## Lo que nunca hará y lo que viene

- Nunca, ni con permiso: aplicar una propuesta, aprobar un trimestre, marcarlo como presentado, emitir una factura VERI*FACTU, enviar
  nada a la AEAT ni leer facturas nuevas con la API (gasta dinero).
- Siguiente: MCP remoto con OAuth cuando el programa esté en la nube.
