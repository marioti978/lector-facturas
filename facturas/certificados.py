"""El certificado electrónico del negocio como lo tiene una persona: el fichero .p12 o .pfx que da la FNMT o que se exporta del navegador o de Windows, con el
certificado y su clave dentro y una contraseña. Antes había que convertirlo a mano en dos ficheros PEM, con órdenes de openssl, para poder emitir con VERI*FACTU.
También valen esos dos PEM.

La conexión con la AEAT y la firma piden los dos PEM en un fichero: de un .p12 se sacan con openssl a una carpeta temporal que solo puede leer la persona, con la clave
cifrada con la misma contraseña, y se borran en cuanto se han usado. La contraseña no se guarda ni queda en la línea de órdenes."""
import functools
import inspect
import os
import secrets
import shutil
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .version import ORDEN


def es_p12(ruta):
    """Por lo que lleva dentro, no por su nombre: un PEM es texto y un .p12 empieza como todo lo que va en DER."""
    try:
        with open(ruta, "rb") as f:
            return f.read(1) == b"\x30"
    except (OSError, TypeError, ValueError):
        return False


def par(certificado, clave):
    """(certificado, clave): la de un .p12 va en el mismo fichero y no hace falta decir otra."""
    return certificado, clave or (certificado if certificado and es_p12(certificado) else "")


@contextmanager
def en_pem(certificado, clave, contraseña=None):
    """(certificado, clave) en PEM, los que se dan o los que se sacan del .p12. `contraseña`: texto o función que la pide."""
    if not es_p12(certificado):
        yield certificado, clave
        return
    with tempfile.TemporaryDirectory(prefix="asiento-") as d:
        suyos = Path(d) / "certificado.pem", Path(d) / "clave.pem"
        _sacar(certificado, contraseña or "", *suyos)
        yield tuple(map(str, suyos))


def _sacar(p12, contraseña, cert, clave):
    from .emitir import NoSePuede

    protegida = ("-aes256",) if contraseña else ("-nodes",)
    for antiguo in ((), ("-legacy",)):  # los que exportan Windows y los navegadores de hace años van cifrados de una forma que openssl ya solo abre si se le dice
        r = _openssl("pkcs12", "-in", str(p12), "-clcerts", "-nokeys", "-out", str(cert), *antiguo, contraseña=contraseña)
        if not r.returncode:
            r = _openssl("pkcs12", "-in", str(p12), "-nocerts", "-out", str(clave), *protegida, *antiguo, contraseña=contraseña, dos=bool(contraseña))
        if not r.returncode and cert.exists() and b"BEGIN CERTIFICATE" in cert.read_bytes() and b"PRIVATE KEY" in clave.read_bytes():
            return
    dicho = r.stderr.decode(errors="replace").lower()
    if "provider" in dicho:  # el openssl de este ordenador no trae lo de antes
        raise NoSePuede("No se ha podido abrir el certificado: está guardado con un cifrado antiguo que este ordenador no conoce. Vuelve a exportarlo, con su clave privada, desde "
                        "donde lo tengas instalado (el navegador o Windows, eligiendo AES256-SHA256) y usa ese fichero.")
    raise NoSePuede("No se ha podido abrir el certificado: la contraseña no es esa." if "mac verify" in dicho or "invalid password" in dicho else
                    "No se ha podido abrir el certificado: ese fichero no es un .p12 o .pfx con su clave dentro. Al exportarlo hay que marcar que lleve la clave privada.")


def _modulos():
    """Dónde está lo que openssl carga aparte para los cifrados de antes (`-legacy`): en Windows, el que trae el instalador está a su lado y él lo busca donde se compiló."""
    suyo = Path(shutil.which("openssl") or "").parent
    return {} if os.environ.get("OPENSSL_MODULES") or not (suyo / "legacy.dll").exists() else {"OPENSSL_MODULES": str(suyo)}


def _openssl(*args, contraseña, dos=False):
    """`openssl` con la contraseña del fichero y, con `dos`, la misma para la clave que sale. Por una tubería o, en Windows, que no las hereda, en una variable del
    entorno solo de ese proceso."""
    from .emitir import NoSePuede

    entorno, leer = os.environ | _modulos(), None
    if os.name == "nt":
        nombre = "ASIENTO_" + secrets.token_hex(8).upper()
        entorno[nombre] = contraseña
        de = f"env:{nombre}" if contraseña else "pass:"  # una variable vacía puede no llegar
    else:
        leer, escribir = os.pipe()
        os.write(escribir, (contraseña.encode() + b"\n") * 2)
        os.close(escribir)
        de = f"fd:{leer}"
    try:
        return subprocess.run(["openssl", *args, "-passin", de, *(["-passout", de] if dos else [])], capture_output=True, env=entorno, stdin=subprocess.DEVNULL,
                              pass_fds=() if leer is None else (leer,))
    except FileNotFoundError:
        raise NoSePuede(f"Para abrir un certificado .p12 hace falta openssl ({ORDEN} comprobar dice cómo instalarlo).") from None
    finally:
        if leer is not None:
            os.close(leer)


def desde_p12(firmar):
    """`firmar(documento, certificado, clave, …)`, que quiere los dos PEM, también con un .p12."""
    firma = inspect.signature(firmar)

    @functools.wraps(firmar)
    def con_pem(documento, certificado, clave, *a, **k):
        with en_pem(certificado, clave, firma.bind(documento, certificado, clave, *a, **k).arguments.get("contraseña")) as (cert, suya):
            return firmar(documento, cert, suya, *a, **k)
    return con_pem
