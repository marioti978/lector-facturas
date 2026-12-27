# Perfil 11: fisioterapia y estética, con prorrata general

Inventado. La fisioterapia es un servicio sanitario exento sin derecho a deducir (art. 20.Uno.3.º de la Ley del IVA); la estética lleva
el 21 %. Con las dos, solo se deduce la parte del IVA de las compras que dice el porcentaje de prorrata (arts. 102 a 105).

## 2025: el primer año

- Ventas de cada trimestre: 7.500 de fisioterapia (exenta, escrita al 0 %) y 5.000 de estética al 21 % (1.050 de IVA).
- Primer año: el porcentaje provisional lo propone el negocio a Hacienda (art. 105.Dos): 40 %, escrito en «Datos del año».
- Definitivo (art. 104.Dos): 20.000 / 50.000 = 40 %. Igual que el provisional: casilla 44 del 4T = 0.
- 1-mar: equipo de electroterapia, 5.000 + 1.050 de IVA, bien de inversión. Se deduce el 40 %: 420 (casillas 30 y 31 del 1T).
  Lo que no se deduce (630) es más valor del bien: 5.630 (el que se escribe en «Bienes»).
- 303 del 1T: 1.050 − 420 = 630. Del 2T al 4T: 1.050 cada uno.
- 390: deducible de bienes de inversión 420 (51 y 64); prorrata, 50.000 (115) y 20.000 (116).

## 2026

- Ventas de cada trimestre: 5.000 de fisioterapia y 7.500 de estética (1.575 de IVA). Definitivo: 30.000 / 50.000 = 60 %.
- Provisional: el definitivo de 2025, 40 % (art. 105.Dos), que sale solo de los datos de 2025.
- Compras (todas por el porcentaje: la prorrata es la general; el uso de cada proveedor solo sirve para comparar con la especial):

| Compra | Base | IVA | Se deduce (40 %) | IVA al 60 % |
|---|---:|---:|---:|---:|
| Luz, cada trimestre | 300 | 63 | 25,20 | 37,80 |
| Productos de estética (2T) | 2.000 | 420 | 168,00 | 252,00 |
| Material de fisioterapia (3T) | 1.000 | 210 | 84,00 | 126,00 |

- 303 de cada trimestre (casillas 28 y 29, 45 y 46):
  - 1T: 300 y 25,20; 1.575 − 25,20 = 1.549,80.
  - 2T: 2.300 y 193,20 (25,20 + 168); 1.575 − 193,20 = 1.381,80.
  - 3T: 1.300 y 109,20 (25,20 + 84); 1.575 − 109,20 = 1.465,80.
  - 4T: 300 y 25,20, más las regularizaciones.
- Casilla 44 (art. 105.Tres): IVA del año al 60 % menos lo deducido al 40 %.
  Al 60 %: 4 × 37,80 + 252 + 126 = 529,20. Deducido: 4 × 25,20 + 168 + 84 = 352,80. Diferencia: **176,40**.
- Casilla 43 (arts. 107 a 109): el equipo de 2025 se compró con el 40 % y en 2026 el definitivo es del 60 %: 20 puntos, más de 10.
  Se regulariza una quinta parte (cinco años: el de la compra y los cuatro siguientes): 1.050 × (60 − 40) % / 5 = **42,00**.
- 4T: 45 = 25,20 + 42 + 176,40 = 243,60; 46 = 1.575 − 243,60 = 1.331,40.
- 390: deducible de compras corrientes 352,80 (49), regularización de inversiones 42 (63), por la prorrata definitiva 176,40 (522);
  suma de deducciones 571,20 (64); devengado 4 × 1.575 = 6.300 (47); resultado 5.728,80 (65 y 86), lo mismo que los cuatro 303 (95).
  Prorrata: 50.000 (115), 30.000 (116), tipo G (117) y 60 % (118).
- ¿Obligatoria la especial? (art. 103.Dos.2.º). Con la general se deducirían 529,20; con la especial, lo de estética entero (420), lo
  de fisioterapia nada y la luz al 60 % (151,20): 571,20. La general no deduce más: no es obligatoria, y no se avisa.
- 130 del 4T (en `tests/test_prorrata.py`, porque los gastos de difícil justificación dependen del RDL 43/2026): el IVA no deducido es
  gasto (luz 337,80 cada trimestre, productos 2.252, material 1.126) y las regularizaciones (218,40) son ingreso del año, que resta en la 02.
