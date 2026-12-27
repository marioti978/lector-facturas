"""El formato de los datos de cada carpeta y su puesta al día.

El número va en la propia base de datos (`PRAGMA user_version`), así que cambia a la vez que ella. Al abrir una carpeta:
- con un número más viejo que `FORMATO`, se hace una copia (ver `copias`) y se aplican, por orden, las migraciones que faltan;
- con uno más nuevo, no se abre: la hizo una versión más nueva del programa y esta podría estropearla.

Para cambiar el formato: subir `FORMATO` y añadir a `MIGRACIONES` la función que pasa del anterior al nuevo. Recibe la bandeja y una
conexión ya en transacción; lo que haga se aplica entero o nada. Nunca debe tocar lo emitido (emitidas, registros, envíos, correcciones)."""

FORMATO = 2


class CarpetaNueva(Exception):
    """La carpeta es de una versión más nueva del programa."""


def _1(b, db):
    """Punto de partida: las carpetas de antes de que hubiera número ya tienen este formato (las tablas se crean solas al abrirlas)."""


def _2(b, db):
    """Lo de antes vale tal cual (se entiende al leerlo). Al revés no, y por eso cambia el número: la versión 0.3 factura con el IVA encima un presupuesto escrito con el IVA dentro
    («con_iva»), da por presentado el 390 con el 4.º trimestre aunque su cierre diga que no, y al guardar un trimestre borra lo que no conoce: el día en que empezó o cerró
    el negocio, la Seguridad Social del trabajador, los gastos que no se deducen…"""


MIGRACIONES = {1: _1, 2: _2}


def poner_al_dia(b):
    """Comprueba el formato de la carpeta y la pone al día. Devuelve los números aplicados (vacío si ya estaba)."""
    with b._db() as db:
        tiene = db.execute("PRAGMA user_version").fetchone()[0]
    if tiene > FORMATO:
        raise CarpetaNueva(
            f"Esta carpeta es de una versión más nueva del programa (formato {tiene}; este entiende hasta el {FORMATO}). "
            "Actualiza el programa antes de abrirla: con esta versión se podrían estropear sus datos."
        )
    if tiene == FORMATO:
        return []
    nueva = tiene == 0 and not _hay_datos(b)
    if not nueva:
        from . import copias

        copias.hacer(
            b, f"antes de poner los datos al día (formato {tiene} → {FORMATO})"
        )
    hechas = []
    with b._db() as db:
        db.execute("BEGIN IMMEDIATE")
        try:
            tiene = max(tiene, db.execute("PRAGMA user_version").fetchone()[0])  # otra ventana, u otro programa, la puede haber puesto al día mientras se copiaba
            for n in range(tiene + 1, FORMATO + 1):
                if not nueva:
                    MIGRACIONES[n](b, db)
                hechas.append(n)
            db.execute(f"PRAGMA user_version = {FORMATO}")
            db.execute("COMMIT")
        except BaseException:
            db.rollback()
            raise
    return hechas


def _hay_datos(b):
    with b._db() as db:
        return bool(db.execute("SELECT 1 FROM facturas LIMIT 1").fetchone()) or any(
            f.suffix == ".json" for f in b.datos.iterdir()
        )
