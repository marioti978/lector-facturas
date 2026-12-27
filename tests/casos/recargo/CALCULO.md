# Perfil 4: tienda en recargo de equivalencia — cómo sale `esperado.json`

Calculado a mano, sin el programa. Todo inventado. Tienda de ropa (651.2, A03), persona física, recargo de equivalencia en el IVA y
estimación directa simplificada en el IRPF. Beneficio de 2025: 15.000 (sin rebaja en la casilla 13).

## Reglas

- **IVA:** en recargo no se presenta el 303 ni el 390. El IVA de las ventas no se ingresa y el de las compras (con el recargo) no se
  deduce (Ley del IVA, arts. 154 a 163). Lo que compra en otro país de la UE sí lo liquida, IVA y recargo, con el modelo 309 (art. 156
  de la ley y 71.8.4.º del Reglamento), solo en el trimestre en que lo compra y en el plazo del 303.
- **IRPF:** el IVA que cobra es ingreso y el que paga, con el recargo, es gasto (Manual práctico de Renta). También el IVA y el recargo
  que paga con el 309.

## El año

- **Ventas (21 %), base por trimestre:** 18.000, 24.000, 15.000 y 30.000. Ingreso para el 130 (con el IVA): 21.780, 29.040, 18.150 y
  36.300.
- **Gasto de cada trimestre** (todo con su IVA):
  - Mercancía del proveedor habitual: 3.000 + 630 + 156 de recargo, al mes; 11.358 al trimestre.
  - Luz: 121 al mes, 363 al trimestre.
  - Alquiler a una persona física: 800 + 168, con 152 de retención; gasto 968 al mes, 2.904 al trimestre.
  - Gestoría: 121 al trimestre.
  - Cuota de autónomo: 900 al trimestre.
  - Total: **15.646**.
- **Además:**
  - En mayo, tela a Italia por 4.000 sin IVA en la factura. Paga con el 309 el 21 % (840) y el 5,2 % (208): gasto 5.048 en el 2T.
  - En agosto, una factura de mercancía sin el recargo: 500 + 105 = 605 en el 3T. El programa tiene que avisar.

## 130

| | 1T | 2T | 3T | 4T |
|---|---|---|---|---|
| 01 ingresos acumulados | 21.780 | 50.820 | 68.970 | 105.270 |
| gastos acumulados | 15.646 | 36.340 | 52.591 | 68.237 |
| rendimiento previo | 6.134 | 14.480 | 16.379 | 37.033 |
| difícil justificación | 5 % = 306,70 | 5 % = 724 | 5 % = 818,95 | 10 % = 3.703,30 → tope 3.000 |
| 02 | 15.952,70 | 37.064 | 53.409,95 | 71.237 |
| 03 | 5.827,30 | 13.756 | 15.560,05 | 34.033 |
| 04 (20 %) | 1.165,46 | 2.751,20 | 3.112,01 | 6.806,60 |
| 05 | 0 | 1.165,46 | 2.751,20 | 3.112,01 |
| 19 resultado | **1.165,46** | **1.585,74** | **360,81** | **3.694,59** |

## Lo demás

- **303:** a cero los cuatro trimestres.
- **115:** 1 arrendador, base 2.400 y retención 456 cada trimestre. **180:** 9.600 y 1.824.
- **347:** solo el proveedor habitual, 45.432 (11.358 al trimestre), con IVA y recargo.
  - No entran el alquiler (retención, va al 180), Italia (va al 349) ni los demás, que no llegan a 3.005,06.
  - Las ventas son a particulares sin identificar.
- **349 del 2T:** adquisición intracomunitaria (clave A) a IT00001230895 por 4.000.
- **309 del 2T** (situación 2, recargo; hecho imponible 1, adquisición intracomunitaria de bienes): base 4.000 al 21 % (07 y 09), 840; la
  misma base al 5,2 % de recargo (16 y 18), 208; total y resultado (22 y 24), **1.048**. Los demás trimestres, ninguno.
- **Avisos:** en el 2T, que la compra en la UE va con el modelo 309; en el 3T, la compra de mercancía sin recargo.

## Lo que destapó

El programa no contaba como gasto el IVA y el recargo que se pagan con el 309 por la compra en la UE: el 130 del 2T salía 199,12 € más
alto. Está arreglado (`apuntes.RECARGO_UE`).
