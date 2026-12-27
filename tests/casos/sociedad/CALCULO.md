# Perfil 6: sociedad limitada pequeña — cómo sale `esperado.json`

Calculado a mano, sin el programa. Todo inventado. «Carpintería Inventada SL», constituida en 2019, capital de 3.000, cifra de negocios
de 2025 de 300.000 (microempresa). Régimen general del IVA. Balance de apertura (de otro programa): banco 34.000; capital 3.000; reserva
legal 600 (ya es el 20 % del capital); reservas voluntarias 30.400. Sin extracto del banco: lo que se compra y se vende queda pendiente de
pagar y de cobrar, salvo los 202, que se pagan del banco.

## El año

- **Ventas** a una constructora, al 21 %: 60.000, 70.000, 50.000 y 80.000. Total 260.000 + 54.600 de IVA.
- **Madera:** 20.000 + 4.200 cada trimestre. Total 80.000 (cuenta 600).
- **Nave**, a una persona física: 1.500 + 315 al mes, retención del 19 % (285). Total 18.000 (621); 115 de 4.500 / 855 cada trimestre.
- **Dos empleados:** 2.000 al mes cada uno con 300 de retención; Seguridad Social de la empresa, 1.300 al mes. Sueldos 48.000 (640) y
  Seguridad Social 15.600 (642); 111 de 12.000 / 1.800 cada trimestre.
- **Sierra de control numérico** el 1-mar: 24.000 + 5.040. Maquinaria al 12 % por días (306 de 365): 2.414,47 (681).
- **Cesta de Navidad para la familia del socio:** 300 + 63. Es una liberalidad, así que ni el IVA se deduce ni es gasto fiscal (art. 15.e
  de la Ley 27/2014). Va a gasto contable por 363 (629) y al 200 como aumento.

## 303

- **1T:** 12.600 − (madera 4.200 + nave 945 + sierra 5.040) = **2.415**.
- **2T:** 14.700 − 5.145 = **9.555**.
- **3T:** 10.500 − 5.145 = **5.355**.
- **4T:** 16.800 − 5.145 = **11.655**. La cesta no deduce.

## Impuesto sobre Sociedades

- **202** (art. 40.2: 18 % de la cuota íntegra del último 200 vencido menos retenciones):
  - 1P, con el 200 de 2024: 8.000 → **1.440**.
  - 2P y 3P, con el de 2025: 10.000 → **1.800** cada uno.
  - Total pagado: 5.040.
- **200:**
  - Resultado contable antes del impuesto: 260.000 − (80.000 + 18.000 + 48.000 + 15.600 + 363 + 2.414,47) = 95.622,53.
  - Más la cesta (363): base **95.985,53**.
  - Tipos de 2026 para microempresas (disp. trans. 44.ª.2 de la Ley 27/2014): 19 % de 50.000 = 9.500, y 21 % de 45.985,53 = 9.656,96.
    Cuota íntegra **19.156,96**.
  - Menos los 202 (5.040): **14.116,96** a ingresar.
- **Resultado del ejercicio:** 95.622,53 − 19.156,96 = **76.465,57**. Como la reserva legal ya llega al 20 % del capital, va entero a
  reservas voluntarias (113).

## Cuentas anuales (modelo de pymes, BOE-A-2026-11581)

- **Activo:**
  - Inmovilizado material (11200): 24.000 − 2.414,47 = 21.585,53.
  - Clientes (12382): 260.000 × 1,21 = 314.600.
  - Efectivo (12700): 34.000 − 5.040 = 28.960.
  - Total **365.145,53**.
- **Patrimonio neto:**
  - Capital (21110): 3.000.
  - Reservas (21360): 31.000.
  - Resultado (21700): 76.465,57.
  - Total 110.465,57.
- **Pasivo corriente:**
  - Proveedores (32582): madera 96.800.
  - Otras deudas a corto plazo (32390): la sierra, 29.040.
  - Otros acreedores (32590), 128.839,96:
    - nave neta de retención, 18.360;
    - cesta, 363;
    - sueldos netos, 40.800;
    - Seguridad Social, 15.600;
    - retenciones, 10.620;
    - IVA de los cuatro trimestres, 28.980;
    - Impuesto sobre Sociedades, 14.116,96.
  - Total 254.679,96. Pasivo y patrimonio: **365.145,53**.
- **Pérdidas y ganancias:**
  - Cifra de negocios (40100): 260.000.
  - Aprovisionamientos (40400): −80.000.
  - Personal (40600): −63.600.
  - Otros gastos de explotación (40700): −18.363.
  - Amortización (40800): −2.414,47.
  - Resultado de explotación (49100) y antes de impuestos (49300): 95.622,53.
  - Impuesto (41900): −19.156,96.
  - Resultado (49500): **76.465,57**.
- **Depósito:** el ZIP se hace sin errores. Validado aparte con Arelle contra la taxonomía del ICAC y con el esquema del anexo II
  (`scripts/validar_deposito.py`): «bien» en los tres ficheros.

## Lo que destapó

La sierra estaba escrita en «Año» sin elegir de qué factura era. El programa avisaba de que faltaba darla de alta y la contabilidad la
contaba dos veces: la factura y, además, como aportada por un socio (24.000 de más en el activo y en las deudas). Ahora, si fecha y
valor coinciden con una factura marcada como bien de inversión, se toma como esa (`bienes.enlazar`).
