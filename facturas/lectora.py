"""Leer lo que hay sin leer en la carpeta: la tanda de la orden `leer` y la de la pantalla («Leer las que faltan», en «Facturas»).

La pantalla lee en un hilo, una tanda cada vez, cuando una persona lo pide: sin instalar nada (`reconocer`: lo que dice el texto), en este ordenador
con un modelo (Ollama, sin coste y sin que nada salga de él) o con la API de Claude, solo si el programa se abrió con su clave y con un tope en dólares
que escribe esa persona. El PDF que se lee bien sin modelo no llega a ninguno: ni se espera ni se paga por él."""
import http.client
import json
import os
import sqlite3
import threading
import urllib.error
import urllib.request
from pathlib import Path

from . import privado
from .leer import MODELO as MODELO_LOCAL
from .leer import URL

MODELO_API = "claude-haiku-5-5"
SIN_LEER = {"leido": None, "contraste": None, "visto": False, "coste": 0}


class Parada(Exception):
    """La tanda no sigue; lo ya leído está guardado. `tope`: se paró por haber gastado lo dicho."""

    def __init__(self, texto, tope=False):
        super().__init__(texto)
        self.tope = tope


def local(modelo, cliente, nif):
    """(leer una factura, errores de esa factura, errores que paran todo, si el modelo ve imágenes). ValueError si Ollama no está."""
    from .leer import leer_factura, preparar, responde

    ve = preparar(modelo)

    def leer(f, texto, origen):
        try:
            return leer_factura(f, texto, origen, modelo, cliente, nif, ve)
        except urllib.error.HTTPError as e:
            # un error de Ollama con una factura (una imagen que no acepta) es de esa factura. Si tampoco contesta a una pregunta de
            # nada (no le cabe el modelo en la memoria, se ha quedado colgado) es de todas: se para sin guardar ninguna como «no se
            # pudo leer», que habría que escribirlas todas a mano
            if responde(modelo):
                raise
            raise Parada(f"Parado en {f.name}: Ollama da error con el modelo {modelo} (error {e.code}) aunque no se le dé ninguna factura. "
                         "Cierra Ollama, vuelve a abrirlo y prueba otra vez. Lo ya leído está guardado.") from None

    # sin conexión, de todas
    return leer, (urllib.error.HTTPError, ValueError, KeyError, TypeError), OSError, ve


def api(modelo, cliente, nif):
    """Lo mismo con la API de Claude: la factura sale del ordenador y cuesta."""
    import anthropic

    from .leer_claude import leer_factura

    servicio = anthropic.Anthropic()
    return (lambda f, texto, origen: leer_factura(f, texto, origen, modelo, cliente, nif, servicio),
            (anthropic.BadRequestError, ValueError, KeyError), anthropic.APIError, True)


def reglas():
    """Lo mismo sin ningún modelo: lo que dice el texto (del escaneo, el que saca el OCR) y, si no dice nada, sin leer."""
    return None, (), (), True


def _turno(b):
    """El turno para leer en esa carpeta, o None si ya lee otro (otra ventana abierta con la misma carpeta, o la orden `leer`): los dos
    leerían lo mismo y, con la API, se pagaría dos veces. Vale entre programas, y se suelta al cerrarlo."""
    f = b.datos / "leyendo.lock"
    privado.crear_vacio(f)
    cerrojo = open(f, "r+")  # noqa: SIM115 (el turno dura lo que la tanda, que es quien lo cierra)
    try:
        if not privado.tomar(cerrojo, esperar=False):  # lo tiene otro
            cerrojo.close()
            return None
    except OSError:  # una carpeta donde no hay cerrojos (algunas de red): como antes de haberlos, sin turno
        pass
    return cerrojo


def tanda(b, nuevas, lectura, malas, corte, tope=None):
    """Lee y guarda una a una las `nuevas` (de `Bandeja.nuevas`). Da (fichero, coste, fallo) de cada una: con fallo, queda guardada sin
    leer para que la vea una persona. `Parada` si no tiene sentido seguir, o si en esa carpeta ya está leyendo otro."""
    from .separar import al_leer
    from .texto import hay_ocr, leer_texto

    turno = _turno(b)
    if turno is None:
        raise Parada("Ya se están leyendo las facturas de esta carpeta en otra ventana del programa. Espera a que acabe: lo que lea "
                     "saldrá también aquí.")
    try:
        gastado = 0
        for i, f in nuevas:
            if tope is not None and gastado >= tope:
                raise Parada(f"Parado: se ha llegado al tope de {tope} $. Quedan facturas sin leer.", tope=True)
            if b.tiene(i):  # la leyó otro desde que se hizo la lista
                continue
            texto, origen = leer_texto(f)
            mas = {"escaneo": origen == "escaneo", **al_leer(f, texto, origen)}
            l, fallo = {**SIN_LEER, **mas}, None
            sin_modelo, clara = b.por_reglas(i, f, texto, mas) if lectura is None or origen == "texto" else (None, False)
            if clara or lectura is None:
                l = {**sin_modelo, **({"sin_ocr": True} if origen == "escaneo" and not texto.strip() and not hay_ocr() else {})}
            elif origen != "ilegible":
                try:
                    l = {**lectura(f, texto, origen), **mas}
                except malas as e:  # esta no se deja leer: la verá una persona
                    if "credit" in str(e):  # la API contesta igual a un fichero malo que a una cuenta sin saldo
                        raise Parada(f"Parado en {f.name}: la cuenta de la API no tiene saldo. Lo ya leído está guardado.") from None
                    fallo = type(e).__name__
                except corte as e:  # sin red, sin sesión, sin saldo o sin Ollama: no tiene sentido seguir
                    raise Parada(f"Parado en {f.name}: {type(e).__name__}. Lo ya leído está guardado.") from None
            try:
                b.guardar(i, f, texto, l)
            except sqlite3.IntegrityError:  # otro la ha guardado mientras se leía (en una carpeta sin cerrojos): vale la suya
                pass
            gastado += l["coste"]
            yield f, l["coste"], fallo
    finally:
        turno.close()


def _fichero():
    return Path(os.environ.get("FACTURAS_MAQUINA") or Path.home() / ".local/state/facturas") / "lector.json"


def modelo_local():
    """El modelo de Ollama con que se lee en este ordenador: el elegido en la pantalla (`<máquina>/lector.json`) o el de `leer.MODELO`."""
    try:
        m = json.loads(_fichero().read_text()).get("modelo")
    except (OSError, ValueError, AttributeError):
        m = None
    return m if isinstance(m, str) and m else MODELO_LOCAL


def _ollama(ruta, cuerpo=None, espera=3):
    """La respuesta de Ollama, abierta (la descarga de un modelo llega línea a línea)."""
    r = urllib.request.Request(f"{URL}/{ruta}", json.dumps(cuerpo).encode() if cuerpo is not None else None, {"Content-Type": "application/json"})
    return urllib.request.urlopen(r, timeout=espera)


def en_este_ordenador():
    """Con qué se cuenta para leer aquí: si Ollama contesta, los modelos que tiene, el elegido y si lo tiene."""
    modelo = modelo_local()
    try:
        with _ollama("tags") as f:
            modelos = sorted(m["name"] for m in json.load(f).get("models", []))
    except (OSError, ValueError, KeyError, TypeError):
        return {"esta": False, "modelos": [], "modelo": modelo, "tiene": False}
    return {"esta": True, "modelos": modelos, "modelo": modelo, "tiene": modelo in modelos or f"{modelo}:latest" in modelos}


def elegir(modelo):
    """Guarda con qué modelo se lee en este ordenador. ValueError si Ollama no lo tiene."""
    if modelo not in en_este_ordenador()["modelos"]:
        raise ValueError("Ollama no tiene ese modelo en este ordenador.")
    f = _fichero()
    privado.carpeta(f.parent)
    privado.sustituir(f, json.dumps({"modelo": modelo}))


class Descarga:
    """La descarga del modelo, que pide una persona desde la pantalla: la hace Ollama y aquí solo se sigue. Una para todo el programa."""

    def __init__(self):
        self._cerrojo = threading.Lock()
        self._hilo = None
        self._e = {"bajando": False, "hecho": 0, "total": 0, "error": "", "modelo": ""}

    def ver(self):
        return dict(self._e)

    def empezar(self, modelo):
        with self._cerrojo:
            if not self._e["bajando"]:
                self._e = {"bajando": True, "hecho": 0, "total": 0, "error": "", "modelo": modelo}
                self._hilo = threading.Thread(target=self._bajar, args=(modelo,), daemon=True)
                self._hilo.start()
        return self.ver()

    def _bajar(self, modelo):
        error, capas, acabada = "", {}, False  # un modelo son varios ficheros: cada uno dice lo suyo
        cortada = "La descarga se ha cortado. Comprueba que Ollama sigue abierto y que hay Internet, y vuelve a pulsar: sigue por donde iba."
        try:
            with _ollama("pull", {"model": modelo, "stream": True}, espera=120) as f:
                for linea in f:
                    d = json.loads(linea)
                    if d.get("error"):
                        error = f"Ollama no ha podido descargar el modelo {modelo}: {str(d['error'])[:200]}"
                        break
                    acabada = acabada or d.get("status") == "success"
                    if d.get("digest") and d.get("total"):
                        capas[d["digest"]] = (d.get("completed", 0), d["total"])
                        self._e = {**self._e, "hecho": sum(h for h, _ in capas.values()), "total": sum(t for _, t in capas.values())}
            if not error and not acabada:  # Ollama se cerró entre dos trozos: se acababa sin decir nada, con el modelo a medias
                error = cortada
        except urllib.error.HTTPError as x:
            error = f"Ollama no deja descargar el modelo {modelo} (error {x.code})."
        except (OSError, ValueError, http.client.HTTPException):  # también un corte a medio trozo (IncompleteRead), que no es un OSError
            error = cortada
        except Exception as x:  # noqa: BLE001 (un hilo que muere callado dejaría la pantalla «descargando» para siempre)
            from . import fallos

            fallos.apuntar(x, "lectora descarga")
            error = "La descarga se ha parado por un fallo del programa. Vuelve a pulsar: sigue por donde iba."
        self._e = {**self._e, "bajando": False, "error": error}

    def esperar(self, segundos=None):
        if self._hilo:
            self._hilo.join(segundos)


DESCARGA = Descarga()


class Lectora:
    """La lectura desde la pantalla. `lectores`: {«reglas» | «local» | «api»: función como `local`}, para las pruebas."""

    def __init__(self, bandeja, lectores=None):
        self.b = bandeja
        self._lectores = {"reglas": lambda *a: reglas(), **(lectores or {"local": lambda *a: local(modelo_local(), *a), "api": lambda *a: api(MODELO_API, *a)})}
        self._cerrojo = threading.Lock()
        self._hilo = None
        self._e = {"leyendo": False, "hechas": 0, "total": 0, "gastado": 0, "dicho": "", "error": ""}

    def ver(self):
        """Lo que enseña la pantalla. Mientras se lee no se vuelve a contar la carpeta (hay que abrir cada fichero)."""
        from .texto import hay_ocr

        e = dict(self._e)
        e["sin_leer"] = e["total"] - e["hechas"] if e["leyendo"] else sum(1 for _ in self.b.nuevas())
        # la API solo se ofrece si el programa se abrió con su clave; de ella no se mira más que si está
        if not e["leyendo"]:  # mientras se lee no se pregunta a Ollama, que está ocupado
            e |= {"local": en_este_ordenador(), "descarga": DESCARGA.ver(), "dentro": self.b.de_dentro()}
        return {**e, "ocr": hay_ocr(), "api": bool(os.environ.get("ANTHROPIC_API_KEY")), "coste_medio": self.b.coste_medio()}

    def empezar(self, como, tope=None):
        """Lee en un hilo todo lo que falta. ValueError, con lo que hay que hacer, si no se puede empezar."""
        if como not in self._lectores:
            raise ValueError("Di cómo se leen: sin modelo, con el de este ordenador o con Claude.")
        if como == "api" and not (type(tope) in (int, float) and 0 < tope <= 100):  # `True` no es un tope (y valdría por 1 $)
            raise ValueError("Para leer con Claude hay que decir cuánto se puede gastar como mucho, en dólares (hasta 100).")
        n = self.b.negocio
        if not n["nif"]:
            raise ValueError("Falta el NIF del negocio que recibe las facturas: sin él no se sabe cuál de los dos NIF de cada factura es "
                             "el del proveedor. Se escribe en «Inicio», en «El negocio».")
        with self._cerrojo:
            if self._e["leyendo"]:
                raise ValueError("Ya se están leyendo.")
            self.b.meter_electronicas()  # las electrónicas entran sin leerlas nadie
            nuevas = list(self.b.nuevas())
            if not nuevas:
                self._e = {**self._e, "hechas": 0, "total": 0, "dicho": "No hay nada sin leer.", "error": ""}
                return self.ver()
            lectura, malas, corte, ve = self._lectores[como](f"{n['nombre']} (NIF {n['nif']})", n["nif"])  # ValueError: Ollama no está
            self._e = {"leyendo": True, "hechas": 0, "total": len(nuevas), "gastado": 0, "dicho": "", "error": ""}
            self._hilo = threading.Thread(target=self._leer, args=(nuevas, lectura, malas, corte, tope if como == "api" else None, ve),
                                          daemon=True)
            self._hilo.start()
        return self.ver()

    def _leer(self, nuevas, lectura, malas, corte, tope, ve):
        error, sin_leer = "", 0
        try:
            for _, coste, fallo in tanda(self.b, nuevas, lectura, malas, corte, tope):
                sin_leer += bool(fallo)
                self._e = {**self._e, "hechas": self._e["hechas"] + 1, "gastado": self._e["gastado"] + coste}
        except Parada as p:
            error = str(p)
        except Exception as x:  # noqa: BLE001 (un hilo que muere callado dejaría la pantalla «leyendo» para siempre)
            from . import fallos

            fallos.apuntar(x, "lectora")
            error = "La lectura se ha parado por un fallo del programa. Lo ya leído está guardado."
        hechas = self._e["hechas"]
        mirar = self.b.por_mirar(i for i, _ in nuevas) if hechas else 0
        if hechas == 1:
            dicho = f"Leída una factura: {'hay que mirarla' if mirar else 'sin dudas'}."
        else:
            dicho = f"Leídas {hechas} facturas" + (", todas sin dudas." if not mirar else ": hay que mirarlas todas." if mirar >= hechas else f": {hechas - mirar} sin dudas y {mirar} para mirar.")
        if sin_leer:
            dicho += " Una no se ha dejado leer: está en la lista, para escribirla a mano." if sin_leer == 1 else \
                f" {sin_leer} no se han dejado leer: están en la lista, para escribirlas a mano."
        if not ve:
            dicho += " El modelo de este ordenador no ve imágenes: las fotos quedan todas para mirarlas."
        if self._e["gastado"]:
            dicho += f" Coste: {self._e['gastado']:.3f} $."
        self._e = {**self._e, "leyendo": False, "dicho": dicho if hechas or not error else "", "error": error}

    def esperar(self, segundos=None):
        if self._hilo:
            self._hilo.join(segundos)
