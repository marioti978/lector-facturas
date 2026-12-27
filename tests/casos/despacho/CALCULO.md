# Perfil 8: despacho con varios clientes, usuarios y agente — qué se espera y por qué

Este perfil no calcula impuestos nuevos: junta los clientes de tres perfiles (abogada, 1; bar, 2; tienda en recargo, 4) en un despacho y
comprueba lo que hace la gente y su agente de IA por MCP. Las cifras son las ya calculadas a mano en esos perfiles; solo cambia lo que se
acepta, y eso está rehecho aquí.

## Personas (docs/agente-mcp.md)

- **Eva, titular:** ve los tres clientes, su agente propone y ella decide.
- **Luis, contable de la abogada y el bar:** ve solo esos dos. Su agente propone y él decide.
- **Marta, consulta de la tienda:** ve solo la tienda. Su agente no tiene herramientas de proponer.

## Lo que se comprueba

1. **Quién ve qué:** Eva ve los tres clientes, Luis dos y Marta uno. Si Luis pide las facturas de la tienda, la respuesta es que no
   existe. Si el agente de Marta intenta proponer, se rechaza.
2. **El agente consulta lo mismo que calculan los perfiles:**
   - 303 del 4T de la abogada: 1.449.
   - 130 del 4T de la abogada: 103,58.
   - 111 del 2T del bar: 450.
   - 130 del 3T de la tienda: 360,81.
   - `explicar_casilla` de la casilla 09 del 303 del 4T de la abogada: 1.680, que sale de 3 apuntes (las ventas de 3.000, 4.000 y 1.000
     al 21 %; la rectificativa va a la 14-15).
3. **Propuesta de factura:**
   - A la abogada le llega una factura electrónica de papelería (100 + 21) con el NIF del proveedor mal (un dígito cambiado). Queda por
     revisar con «NIF del emisor no válido».
   - El agente de Luis propone aprobarla con el NIF corregido y explica por qué. Queda pendiente y nada cambia: el 303 sigue en 1.449.
   - Eva la acepta.
4. **Propuesta de tipo de gasto:** ya con la factura aprobada y su NIF bueno, el agente propone que el proveedor es «otros servicios»
   (G22). Luis la acepta.
5. **Después:**
   - 303 del 4T: 1.449 − 21 = **1.428**.
   - 130 del 4T, con 100 más de gasto:
     - Gastos acumulados 7.993,84 y rendimiento previo 12.806,16.
     - Difícil justificación, 10 %: 1.280,62. Casilla 02: 9.274,46. Casilla 03: 11.525,54.
     - Casilla 04 (20 %): 2.305,11. Menos 05 (149,53) y 06 (2.070): **85,58**.
   - No queda nada por revisar.
6. **El registro** (`registro.jsonl`): están los dos intentos rechazados (Luis con la tienda y Marta proponiendo) y no hay ni un
   importe.

## Lo que destapó (arreglado)

El intento del agente de Marta de usar una herramienta que no le toca no quedaba en el registro: el programa lo rechazaba antes de
apuntarlo. La guía dice que cada llamada queda registrada, y un intento de hacer lo que no se puede es justo lo que un despacho querría
ver. Ahora se apunta como «rechazado».

De paso se vio que el agente no puede proponer el tipo de gasto de un NIF que aún no tiene facturas aprobadas, y es razonable: primero
la factura, después su tipo de gasto.
