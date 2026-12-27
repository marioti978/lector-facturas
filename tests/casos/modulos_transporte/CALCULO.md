# Perfil 3b: transportista en módulos que cesa — cómo sale `esperado.json`

Calculado a mano con la Orden HAC/1425/2025 (BOE-A-2025-25272), sin el programa. Todo inventado. Transporte de mercancías por carretera
(722), sin residuos, con un único camión rígido (26 t de masa máxima y 6 t de tara: 20 t de carga) y sin empleados. Se jubila y cesa el
30-sep-2026. Rendimiento de actividades de 2025: 8.900.

## 131

Datos-base a 1 de enero.

- **Fase 1, rendimiento neto previo:** no asalariado 10.090,99 + 20 t × 126,21 = **12.615,19**.
- **Fase 2, minoraciones:**
  - Empleo: 0.
  - Amortización, con el coeficiente máximo de un año entero de lo que hay a 1 de enero:
    - El camión es de 2019; al 25 % quedó amortizado en 2023, así que 0.
    - La carretilla es de junio de 2025: 8.000 × 25 % = 2.000, y le queda más que eso por amortizar.
  - Minorado: 10.615,19.
- **Fase 3, índices:**
  - Especial a.4, un único vehículo: 0,80 → 8.492,15.
  - El de pequeña dimensión no se aplica al transporte, y el de exceso no llega (33.640,86).
- **Reducción del 5 %:** 424,61. Rendimiento para el pago: **8.067,54**.
- **Pagos:** sin asalariados, el 2 % = 161,35 en el 1T, 2T y 3T (trimestres enteros). En el 4T, ya cesado, no hay pago.
- **Rebaja del art. 110.3.c:** con 8.900 el año anterior, se restan 100 en cada trimestre con pago. Resultado: **61,35** en el 1T, 2T y
  3T, y 0 en el 4T.

## 303 (régimen simplificado)

- **Cuota devengada a 1 de enero:** 1 persona × 4.149,99 + 20 t × 388,55 = 11.920,99.
- **Ingreso a cuenta:** 5 % (722, excepto residuos) = **596,05** en el 1T, el 2T y el 3T. El 3T es el del cese, pero como trimestre
  entero con actividad (hasta el 30-sep) ingresa a cuenta como los otros (instrucción 5).
- **El 4T liquida el año**, aunque ya no haya actividad: la cuota anual va en «la última declaración-liquidación del ejercicio»
  (instrucciones 5 y 8), y el formulario del 303 solo admite la liquidación del régimen simplificado en el periodo 4T.
  - Media del periodo con actividad (273 días de 365), escrita por la gestoría: 0,75 personas y 14,96 t. Devengada: 0,75 × 4.149,99 +
    14,96 × 388,55 = 8.925,20.
  - IVA soportado de enero a septiembre: gasóleo 315 × 9 = 2.835 y taller 84 × 3 = 252; el seguro está exento. Total 3.087. Más el 1 %
    de difícil justificación: 89,25. Total 3.176,25.
  - Cuota mínima: 10 % = 892,52. Cuota del año: 5.748,95. Menos lo ingresado a cuenta (596,05 × 3 = 1.788,15): **3.960,80**.

## Lo que destapó

- En el 4T, sin actividad, el programa restaba la rebaja de 100 € y el 131 salía en −100. Está arreglado.
- El programa liquidaba el IVA del año en el trimestre del cese (el 3T: 4.556,85) y dejaba el 4T a cero. El servicio de validación
  de la AEAT (ServaliDos, 22-dic-2026) rechaza ese 3T: la cuota anual y las casillas 48 a 50 «solo pueden tener contenido para 4T».
  Ahora el 3T ingresa a cuenta y el 4T liquida; en el año se paga lo mismo (5.748,95). Los 131 del 1T y el 3T y los 303 del 1T, el 3T
  y el 4T pasan esa validación, que recalcula los módulos, los índices y las cuotas (con NIF inventado solo dice «declarante no
  identificado»).
