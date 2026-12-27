# Lector de facturas con IA y revisión humana

Programa local para llevar las facturas, la contabilidad y los impuestos de un
negocio pequeño o de un despacho. Mete las facturas de proveedores en una
carpeta y salen leídas, comprobadas y listas para la gestoría. **La persona
revisa solo las dudosas.**

El lector de facturas es una parte del programa: lee el PDF, la imagen o la
factura electrónica, comprueba los datos y, si duda, aparta la factura para que
la mire una persona. El resto del motor prepara los libros, los borradores de
impuestos y los ficheros para presentar.

Este repositorio es el **motor** (código y pruebas). No lleva facturas reales,
clientes ni datos de ningún negocio: los ejemplos y las pruebas son inventados.

## Qué hace

- **Leer facturas** de una carpeta, en PDF, foto o formato electrónico. Se puede
  leer sin modelo (con el texto de la factura), con un modelo local (Ollama) o
  con la API de Claude, según se elija.
- **Comprobar** los importes, las cuentas y los datos del proveedor.
- **Apartar las dudosas** para revisión humana; las que están claras se dan por
  buenas.
- **Preparar** libros registro, contabilidad por partida doble, cuentas anuales,
  borradores de impuestos y ficheros para la sede.
- **No presenta nada**: lo que se envía a la AEAT lo firma y decide una persona.

## Datos y privacidad

Todo se guarda en el ordenador donde se instala. No hay servidor del fabricante
ni cuenta en la nube. Solo sale lo que pide una persona, a quien ella elige.
El detalle está en [docs/datos-y-privacidad.md](docs/datos-y-privacidad.md).

## Instalación y uso

Requiere Python 3 y las dependencias de `requirements.txt`. Para leer PDF,
escaneos o certificados hacen falta programas del sistema (`pdftotext`,
`tesseract`, `openssl`…); `python3 -m facturas comprobar` dice cuáles faltan y
cómo instalarlos.

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

python3 -m facturas ejemplo carpeta   # crea facturas inventadas para probar
python3 -m facturas leer carpeta --sin-modelo
python3 -m facturas revisar carpeta
python3 -m facturas --help
```

Guía de instalación: [docs/instalar.md](docs/instalar.md).

## Pruebas

```bash
pip install pytest     # solo hace falta para las pruebas
python -m pytest -q
```

Las pruebas usan datos inventados (`tests/casos/`) y no necesitan facturas
reales.

## Documentación

- [docs/datos-y-privacidad.md](docs/datos-y-privacidad.md) — qué datos guarda y qué sale del ordenador.
- [docs/instalar.md](docs/instalar.md) — instalación en Windows, Linux y macOS.
- [docs/comprobar.md](docs/comprobar.md) — cómo saber que funciona.
- [docs/agente-mcp.md](docs/agente-mcp.md) — conectar un agente de IA al programa (MCP).
- `docs/facturae`, `docs/sii`, `docs/spfe`, `docs/verifactu`, `docs/ticketbai` — formatos y esquemas.
- [docs/licencias.md](docs/licencias.md) — licencias de las piezas de terceros.

## Licencia

Código público para consulta, **todos los derechos reservados**. Se puede ver y
clonar en GitHub, pero no reutilizar, modificar ni redistribuir sin permiso
expreso del autor.

Las piezas de terceros que usa el programa mantienen sus licencias; se detallan
en [docs/licencias.md](docs/licencias.md).
