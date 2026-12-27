"""La pantalla de revisión: una página web que solo se ve desde este ordenador. No lee facturas ni gasta dinero."""
import json
import re
import time
from datetime import date
from . import a_la_vez, agrarios, carpetas, cobros, contable, copias, del_libro, demo, donde, fallos, fondos, impagos, niveles, preparado, rectificar, separar, sustitutivas
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, unquote

from .banco import Banco, Duda, NoEsGasto, dicha
from .bandeja import carpeta_privada, corregir, quieta
from .comprobar import campo
from .cuentas import (Viejo, antes_de_marcar, antes_de_quitar, antes_de_quitar_aparte, año_por_defecto, deshacer_presentado, fichero_informativa, ficheros, ficheros_anual, guardar, guardar_bienes, guardar_renta, guardar_terceros, por_defecto,
                      presentar, presentar_aparte, presentar_mes, deshacer_mes, ver, ver_anual)
from .emitir import Emision, Enviador, NoSePuede, iva_de, la_de_aqui
from .version import AVISO, ORDEN, VERSION
from .extracto import NoSeEntiende
from .importes import cantidad, nif_extranjero, nif_valido, solo_codigo_nif
from .lanzador import AYUDA, web
from .pgc import plan
from .privado import leer_json
from .texto import IMAGEN, no_se_ve, tipo
from .trimestre import AÑOS

WEB = Path(__file__).parent / "web"
ESTATICOS = {"/": ("index.html", "text/html"), "/pantalla.js": ("pantalla.js", "text/javascript"),
             "/trimestre": ("trimestre.html", "text/html"), "/trimestre.js": ("trimestre.js", "text/javascript"), "/comun.js": ("comun.js", "text/javascript"),
             "/resumen": ("resumen.html", "text/html"), "/resumen.js": ("resumen.js", "text/javascript"),
             "/decidir": ("decidir.html", "text/html"), "/decidir.js": ("decidir.js", "text/javascript"),
             "/emitir": ("emitir.html", "text/html"), "/declaracion": ("declaracion.html", "text/html"), "/declaracion.js": ("declaracion.js", "text/javascript"), "/emitir.js": ("emitir.js", "text/javascript"),
             "/tesoreria": ("tesoreria.html", "text/html"), "/tesoreria.js": ("tesoreria.js", "text/javascript"),
             "/anual": ("anual.html", "text/html"), "/anual.js": ("anual.js", "text/javascript"),
             "/banco": ("banco.html", "text/html"), "/banco.js": ("banco.js", "text/javascript"),
             "/portal": ("portal.html", "text/html"), "/portal.js": ("portal.js", "text/javascript"),
             "/contabilidad": ("contabilidad.html", "text/html"), "/contabilidad.js": ("contabilidad.js", "text/javascript"),
             "/propuestas": ("propuestas.html", "text/html"), "/propuestas.js": ("propuestas.js", "text/javascript"),
             "/spfe": ("spfe.html", "text/html"), "/spfe.js": ("spfe.js", "text/javascript"),
             "/sii": ("sii.html", "text/html"), "/sii.js": ("sii.js", "text/javascript"),
             "/venir": ("venir.html", "text/html"), "/venir.js": ("venir.js", "text/javascript"),
             "/almacen": ("almacen.html", "text/html"), "/almacen.js": ("almacen.js", "text/javascript"),
             "/honorarios": ("honorarios.html", "text/html"), "/honorarios.js": ("honorarios.js", "text/javascript"),
             "/tamano.js": ("tamano.js", "text/javascript"), "/estilo.css": ("estilo.css", "text/css"), "/icono.svg": ("icono.svg", "image/svg+xml")}
ESTATICOS |= AYUDA
PAUSA = 3600  # segundos sin escribir en un trimestre para que lo siguiente sea otra línea en el registro del despacho
MAXIMO = 20_000_000  # letras de lo que manda una página: va el trimestre entero, y con uno, quien trae cuatro mil ventas de su tienda ya no podía guardar nada en él


def _personas(despacho):
    """{clave: {nombre, rol, clientes}} de las personas del despacho, y solo el nombre de las que lo fueron; vacío si no tiene o si su lista no se puede leer."""
    try:
        from .despacho import Despacho

        d = Despacho(despacho)
        return {k: {"nombre": n} for k, n in d.nombres().items()} | d.usuarios()
    except Exception:  # noqa: BLE001 (sin ellas no sale ningún nombre, y ya está)
        return {}


def _otros_clientes(b, persona, despacho, volver):
    """[{nombre, nif, enlace}] de los demás clientes que lleva quien la tiene abierta, para ir a uno con Ctrl + K: por la puerta (`volver`), que es la que los abre."""
    try:
        from .despacho import Despacho

        d = Despacho(despacho)  # un ejemplo se abre sin decir quién es: si el despacho tiene personas, salían los clientes de todas
        clientes = d.clientes(persona) if volver and (persona or not d.usuarios()) else []
    except Exception:  # noqa: BLE001 (sin despacho o con su lista rota)
        return []
    return [{"nombre": c["nombre"] or c["clave"], "nif": c["nif"], "enlace": f"{volver.partition('#')[0]}#{persona or ''}/{c['clave']}"} for c in clientes if c["existe"] and c["carpeta"] != str(b.carpeta)]


def _articulos(b):
    from .almacen import Almacen

    return Almacen(b).para_emitir()


def _presupuestos(b):
    """Presupuestos, facturas que se repiten y lo que toca emitir de ellas, para la pantalla «Emitir»."""
    from .presupuestos import Presupuestos

    pr = Presupuestos(b)
    return {"presupuestos": pr.todos(), "recurrentes": pr.recurrentes(),
            "por_emitir": [{k: v for k, v in x.items() if k != "datos"} for x in pr.por_emitir()]}


def _clientes(todas, otros, apuntado, a_mano=()):
    """A quién se le ha hecho una factura completa, un presupuesto o apuntado un suplido, por su nombre y con lo último que se sabe de cada uno, también con
    qué IVA se le factura («21», «0:N2»…; «»: no se sabe): para no escribirlo otra vez en «Emitir». `a_mano`: las líneas de «Ingresos», de las que solo se sabe el nombre y el NIF.
    El de una factura anulada, solo si no sale ya en otro sitio: a lo mejor se anuló porque estaba mal."""
    por = {f["numserie"]: f for f in todas}  # la rectificativa de una de aquí no dice nada nuevo de su cliente; la de una de otro programa, sí
    suyas = [f for f in todas if f.get("destinatario") and not f.get("oss") and not any(la_de_aqui(r, por) for r in f.get("rectificadas") or ())]
    de = lambda x: (x["destinatario"], (x.get("retencion") or {}).get("tipo"), iva_de(x["lineas"]))  # noqa: E731
    vistos = [de(f) for f in suyas if not f["anulada"]]
    vistos += [(c, d.get("retencion"), iva_de(d.get("lineas"))) for d in (x["datos"] for x in otros) if not d.get("oss") and isinstance(c := d.get("cliente") or {}, dict)]
    vistos += [(x, "", "") for x in apuntado]
    for x in a_mano:
        nif = solo_codigo_nif(x.get("nif"))
        if nif_valido(nif) or nif_extranjero(nif):
            iva = iva_de([x]) if nif_valido(nif) or x.get("causa") else ""  # al 0 % y sin decir por qué, a uno de fuera no es que esté exento
            vistos.append(({"nif": nif, "nombre": x.get("nombre"), "pais": "ES" if nif_valido(nif) else "GR" if nif[:2] == "EL" else nif[:2]}, "", iva))
    sale = {}
    for n, (c, retencion, iva) in enumerate([*vistos, *(de(f) for f in suyas if f["anulada"])]):  # de lo más nuevo a lo más viejo
        if (nif := solo_codigo_nif(c.get("nif"))) and c.get("nombre") and (n < len(vistos) or c["nombre"].lower() not in {x["nombre"].lower() for x in sale.values()}):
            sale.setdefault(nif, {k: str(c.get(k) or "") for k in ("nombre", "direccion")} | {"nif": nif, "pais": str(c.get("pais") or "ES"), "recargo": bool(c.get("recargo")),
                                                                                                "retencion": retencion or "", "iva": iva, **({"particular": True} if c.get("particular") else {})})
    return sorted(sale.values(), key=lambda c: c["nombre"].lower())


def _profesional(b):
    """Si a quien emite le retiene IRPF una empresa: un profesional o un artista (el tipo de su actividad en los libros), y no una sociedad."""
    from .apuntes import ACTIVIDADES
    from .libros import actividad

    d = b.hoja(date.today().year)["datos"]
    epigrafe, suya = re.sub(r"\D", "", str(d.get("epigrafe") or ""))[:4], d.get("actividad") if d.get("actividad") in ACTIVIDADES else ""
    return d.get("forma") != "sociedad" and actividad(epigrafe, suya)[0] in ("A04", "A05")


def _para_buscar(b):
    """Lo emitido y los presupuestos, en pocas palabras, para encontrarlos desde cualquier pantalla (Ctrl + K)."""
    from .presupuestos import Presupuestos

    return {"emitidas": [{"numero": f["numserie"], "fecha": f["fecha"], "cliente": (f.get("destinatario") or {}).get("nombre", ""), "nif": (f.get("destinatario") or {}).get("nif", ""),
                          "total": round(f["total"] + f.get("iva_oss", 0), 2), "que": "anulada" if f["anulada"] else ""} for f in Emision(b).todas()]
            + [{"numero": x["numero"], "fecha": x["fecha"], "cliente": x["cliente"], "nif": "", "total": x["total"], "que": f"presupuesto {x['estado']}"} for x in Presupuestos(b).todos()]}


@quieta
def _para_emitir(b, enviador):
    """Todo lo que enseña «Emitir»."""
    from .apuntes import SIN_IVA

    e, año = Emision(b), date.today().year
    todas, cobrado, suyos, otros = e.todas(), cobros.ver(b), fondos.ver(b), _presupuestos(b)
    # de lo más nuevo a lo más viejo; las líneas de una misma factura, en su orden
    a_mano = [x for a in (año, año - 1) for _, filas in sorted(b.hoja(a)["ingresos"].items(), reverse=True) for x in sorted(filas, key=lambda x: str(x.get("fecha") or ""), reverse=True)]
    return {"negocio": b.negocio["nombre"], "nif": b.negocio["nif"], "ajustes": e.ajustes, "falta": e.que_falta(),
            "facturas": todas, "rectificadas": e.rectificadas(todas), "tipo_de_siempre": e.tipo_de_siempre(todas), "clase_de_siempre": e.clase_de_siempre(todas),
            "de_prueba": e.de_prueba(), "primera_de_prueba": e.primera_de_prueba(todas), "sin_iva": SIN_IVA, "profesional": _profesional(b),
            "en_recargo": b.hoja(año)["datos"].get("regimen_iva") == "recargo",  # cobra el IVA, nunca el recargo
            "pendientes": len(e.pendientes()), "cadena": e.comprobar_cadena(), "envio": enviador.estado(),
            "cobros": {x["id"]: x for x in cobrado}, "impagos": impagos.ver(b, todas=todas, cobros=cobrado), "medios": [[k, v] for k, v in cobros.MEDIOS.items()],
            "envios": e.envios()[:20], "spfe": e.spfe(), **otros, "articulos": _articulos(b),
            "fondos": suyos, "recibos": agrarios.ver(b), "clientes": _clientes(todas, [*otros["presupuestos"], *otros["recurrentes"]], suyos["filas"], a_mano),
            "oss": {k: {"nombre": v["nombre"], "tipos": [v["general"], *v["reducidos"]]} for k, v in sorted(_tipos_oss().items())}}


def _firma(b, despacho=None):
    """El nombre del despacho (su marca), si la carpeta es de uno de sus clientes; si no, nada."""
    try:
        from .despacho import Despacho

        d = Despacho(despacho)
        return d.marca()["nombre"] if d.cliente_de(b.carpeta) else ""
    except Exception:  # noqa: BLE001 (sin despacho o con su fichero roto: el mensaje va sin firma)
        return ""


def _tipos_oss():
    from .oss import tabla

    return tabla()


def _inicio(b):
    """Lo de «Inicio» (`resumen`), con los trimestres que vencieron sin marcar en una sola línea."""
    from .pasos import vencido
    from .resumen import ver
    from .revision import juntos

    def llano(v):  # en los niveles llanos, con las palabras de los pasos y de «Para decidir»: «el 1T» no lo entiende quien empieza
        return ". ".join(vencido(v | {"acciones": [{"accion": "presentado"}] * bool(v["aparte"]), "otro": v.get("venir")}))
    r = ver(b)
    return r | {"vencidos": [v | {"llano": llano(v)} for v in juntos(r["vencidos"])]}


def _honorarios(b, despacho=None):
    """Los honorarios del despacho si esta carpeta es la del propio despacho (la que los factura); si no, None."""
    try:
        from .despacho import Despacho
        from .honorarios import Honorarios

        h = Honorarios(Despacho(despacho))
        return h if h.es_propia(b.carpeta) else None
    except Exception:  # noqa: BLE001 (sin despacho o con su fichero roto)
        return None


def servidor(bandeja, puerto=8347, enviador=None, persona=None, solo_ver=False, apuntar=None, volver="", despacho=None, sigue=None):
    """`persona`: quién la abre, si el despacho tiene usuarios; `solo_ver`: su papel solo deja mirar (nada se guarda);
    `apuntar(accion, detalle)`: al registro del despacho, si la carpeta es de un cliente suyo. `sigue`: los tres, como están ahora (`Despacho.vigilar`):
    se pregunta en cada petición, que con la pantalla abierta le pueden cambiar el papel o quitarle el cliente."""
    bandeja.persona, bandeja.despacho = persona or "", despacho
    escrito = {}  # {trimestre o apartado del año: cuándo se guardó algo en él por última vez} (`_escrito`)
    banco = Banco(bandeja)
    copias.del_dia(bandeja)  # una al día, al abrir
    if not solo_ver:
        agrarios.meter(bandeja)  # el recibo que se quedó hecho y sin su compra, si algo lo cortó a medias
    from .movil import Movil

    def puede_guardar():
        try:
            return sigue is None or not sigue()[1]
        except ValueError:
            return False

    movil = Movil(bandeja.carpeta, puede=puede_guardar)  # mandar facturas desde el móvil: cerrado hasta que alguien lo abre
    from .lectora import Lectora

    lectora = Lectora(bandeja)  # leer lo que hay sin leer en la carpeta: solo cuando alguien lo pide
    from .venir import Venida

    venida = Venida(bandeja)  # lo que se deja para traer de otro programa, hasta que se trae
    if enviador is None:
        enviador = Enviador(bandeja)
        enviador.vigilar()

    class Peticion(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _responder(self, cuerpo, formato="application/json", codigo=200):
            b = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo, ensure_ascii=False).encode()
            self.send_response(codigo)
            for k, v in (("Content-Type", formato if formato.startswith(("image", "application/pdf", "application/vnd")) else f"{formato}; charset=utf-8"),
                         ("Content-Length", str(len(b))), ("Cache-Control", "no-store"), ("X-Content-Type-Options", "nosniff"),
                         ("Referrer-Policy", "no-referrer"),
                         ("Content-Security-Policy", "default-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")):
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(b)

        def _de_fuera(self):
            """Otra web abierta en el mismo navegador no debe poder leer ni aprobar nada."""
            propio = self.headers.get("Host") in {f"{h}:{self.server.server_port}" for h in ("127.0.0.1", "localhost")}
            if propio and (self.command == "GET" or self.headers.get("X-Facturas") == "1"):
                return self._ya_no()
            self._responder({"error": "petición no permitida"}, codigo=403)
            return True

        def _ya_no(self):
            """Si quien la abrió ya no puede ver esta carpeta. Las páginas se siguen dando: son ellas las que lo dicen."""
            nonlocal solo_ver, apuntar
            if sigue is None or not self.path.startswith("/api/") or self.path == "/api/abierto":
                return False
            try:
                _, solo_ver, apuntar = sigue()
                return False
            except ValueError as e:
                self._responder({"error": str(e), "volver": volver}, codigo=403)
                return True

        def _perfil(self):
            from .apuntes import leer
            from .cuentas import por_defecto

            año = por_defecto(b=bandeja)[0]
            d = leer(bandeja.hoja(año), año)[3]
            nivel, personas = niveles.leer(persona, despacho), _personas(despacho) if persona else {}
            try:  # lo que espera a una persona no se quita del menú; si no se puede saber, el menú entero
                en_nivel = niveles.menu(nivel, () if nivel == niveles.CLAVES[-1] else niveles.con_algo(bandeja))
            except Exception as e:  # noqa: BLE001
                fallos.apuntar(e, "pantalla perfil nivel")
                en_nivel = niveles.menu(niveles.CLAVES[-1])
            return {"nivel": nivel, "niveles": niveles.NIVELES, "fuera_de_nivel": en_nivel["fuera"], "llano": en_nivel["llano"],
                    "modelos_llanos": niveles.MODELOS if nivel in niveles.LLANOS else {},
                    "nivel_elegido": niveles.elegido(persona, despacho) is not None,  # si no, la pantalla lo pregunta una vez
                    "glosario": niveles.GLOSARIO if nivel in niveles.LLANOS else {},
                    "año": año, "sociedad": d["sociedad"], "recargo": d["recargo"], "modulos": d["modulos"], "simplificado": d["simplificado"],
                    "despacho": apuntar is not None, "persona": persona or "", "solo_ver": bool(solo_ver), "volver": volver,
                    "papel": personas.get(persona, {}).get("rol", ""), "personas": {k: u["nombre"] for k, u in personas.items()},
                    "contabilidad": not (d["recargo"] or d["agricola"] or d["modulos"] or d["simplificado"] or d["anual"]), "version": VERSION,
                    "honorarios": _honorarios(bandeja, despacho) is not None,
                    "ejemplo": demo.cual(bandeja.carpeta),  # si es un negocio inventado, que se vea en todas las pantallas
                    "aviso": AVISO}

        def do_GET(self):
            self._con_registro(self._get)

        def do_POST(self):
            self._con_registro(self._post)

        def _con_registro(self, hacer):
            """Un fallo del programa no se pierde: queda apuntado sin datos del cliente y la pantalla lo dice. Si es del ordenador (el disco lleno), dice cuál."""
            try:
                hacer()
            except ConnectionError:  # la persona se fue a otra pantalla sin esperar la respuesta: lo hecho, hecho está
                self.close_connection = True
            except Exception as e:  # noqa: BLE001
                if not (dicho := fallos.del_ordenador(e)):
                    fallos.apuntar(e, f"pantalla {self.command} {self.path}")
                try:
                    self._responder({"error": dicho or "Fallo del programa. Queda apuntado, sin datos de ningún cliente, para mandarlo a soporte "
                                                       f"({ORDEN} fallos)."}, codigo=500)
                except Exception:  # noqa: BLE001 (la conexión ya no está)
                    pass

        def _get(self):
            if self._de_fuera():
                return
            if self.path in ESTATICOS:
                nombre, formato = ESTATICOS[self.path]
                return self._responder(web(nombre, persona, despacho, "/resumen"), formato)
            if self.path == "/api/abierto":  # si se abre otra vez, esta (`abierto`)
                return self._responder({"huella": self.server.huella})
            if self.path == "/api/facturas":
                return self._responder({"negocio": bandeja.negocio["nombre"], "facturas": bandeja.todas(), "carpeta": str(bandeja.carpeta)})
            if self.path == "/api/movil":
                return self._responder(movil.ver())
            if self.path == "/api/leer":
                return self._responder(lectora.ver())
            if self.path == "/api/copias":
                return self._responder({"copias": copias.lista(bandeja)})
            if self.path == "/api/negocio":
                return self._responder(Emision(bandeja).negocio())
            if self.path == "/api/conservar":
                return self._responder(self._conservar())
            if self.path == "/api/honorarios":
                h = _honorarios(bandeja, despacho)
                if h is None:
                    return self._responder({"error": "Esta carpeta no es la del despacho: los honorarios se llevan desde la suya."}, codigo=404)
                return self._responder(h.ver())
            m = re.fullmatch(r"/api/honorarios/remesa/(REM-\d{8}-\d{3,})\.xml", self.path)
            if m:  # el fichero que se sube al banco: se descarga
                f = (h := _honorarios(bandeja, despacho)) and h.fichero_de(m[1])
                return self._responder(f.read_bytes(), "application/octet-stream") if f else self._responder({"error": "El fichero de esa remesa ya no está en la carpeta del despacho."}, codigo=404)
            if self.path == "/api/perfil":  # qué le toca a este cliente, para enseñar solo lo suyo
                return self._responder(self._perfil())
            if self.path == "/api/resumen":
                return self._responder(_inicio(bandeja))
            if self.path == "/api/plazos.ics":  # los plazos del próximo año, para el calendario de la persona
                from .calendario import fichero

                return self._responder(fichero(bandeja), "text/calendar")
            if self.path == "/api/pasos":  # el inicio de «paso a paso»
                from .pasos import ver as pasos

                return self._responder(pasos(bandeja))
            if self.path == "/api/decidir":
                from .para_decidir import ver as para_decidir

                return self._responder(para_decidir(bandeja))
            if self.path == "/api/clientes":
                return self._responder({"clientes": _otros_clientes(bandeja, persona, despacho, volver)})
            if self.path.startswith("/api/epigrafes/"):  # el suyo, por su número o por lo que hace
                from .epigrafes import buscar

                return self._responder({"hay": buscar(unquote(self.path.removeprefix("/api/epigrafes/"))[:80])})
            if self.path == "/api/sitios":  # los modelos y los apartados de este negocio, para buscarlos con Ctrl + K
                return self._responder({"sitios": donde.sitios(bandeja)})
            if self.path == "/api/declaracion":
                return self._responder(self._declaracion())
            if self.path == "/api/declaracion.pdf":
                from .declaracion import pdf

                return self._responder(pdf(), "application/pdf")
            if self.path == "/api/emitir":
                return self._responder(self._emitidas())
            if self.path == "/api/emitidas":
                return self._responder(_para_buscar(bandeja))
            if self.path == "/api/emitir/de-otro-programa":  # las ventas de «Ingresos» que se pueden rectificar desde aquí
                return self._responder({"facturas": Emision(bandeja).de_otro_programa()})
            if self.path == "/api/spfe":
                return self._responder(self._recibidas_spfe())
            if self.path == "/api/almacen":
                from .almacen import Almacen, resumen_json

                return self._responder({"negocio": bandeja.negocio["nombre"], **resumen_json(Almacen(bandeja))})
            if self.path.partition("?")[0] == "/api/venir":  # «?sustituir=1»: con lo del libro en lugar de lo escrito a mano
                return self._responder(venida.ver("sustituir=1" in self.path))
            m = re.fullmatch(r"/api/sii(?:/(20\d\d))?", self.path)
            if m:
                return self._responder(self._sii(int(m[1]) if m[1] else None))
            m = re.fullmatch(r"/api/emitir/ubl/([A-Z]{1,2}20\d\d-\d{5})", self.path)
            if m:
                try:
                    return self._responder(Emision(bandeja).ubl(m[1]), "application/xml")
                except NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=409)
            m = re.fullmatch(r"/api/emitir/fondos/(20\d\d)\.xlsx", self.path)
            if m:  # el libro de provisiones de fondos y suplidos
                from io import BytesIO

                fondos.escribir(bandeja, int(m[1]), libro := BytesIO())
                return self._responder(libro.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
            m = re.fullmatch(r"/api/emitir/recibo/(RA20\d\d-\d{5})", self.path)
            if m:  # el recibo de una compra a un agricultor
                try:
                    return self._responder(agrarios.pdf(bandeja, m[1]), "application/pdf")
                except NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=404)
            m = re.fullmatch(r"/api/emitir/presupuesto/(P20\d\d-\d{5})", self.path)
            if m:
                from .presupuestos import Presupuestos

                try:
                    return self._responder(Presupuestos(bandeja).pdf(m[1]), "application/pdf")
                except NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=404)
            m = re.fullmatch(r"/api/emitir/pdf/([A-Z]{1,2}20\d\d-\d{5})", self.path)
            if m:
                try:
                    return self._responder(Emision(bandeja).pdf(m[1]), "application/pdf")
                except NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=404)
            if self.path == "/api/tesoreria":
                return self._responder(self._prevision())
            if self.path == "/api/banco":
                return self._responder(banco.ver())
            if self.path == "/api/propuestas":
                from .propuestas import Propuestas

                return self._responder({"negocio": bandeja.negocio["nombre"], "persona": persona or "", "solo_ver": solo_ver, "propuestas": Propuestas(bandeja).ver()})
            m = re.fullmatch(r"/api/trimestre(?:/(20\d\d)/([1-4]))?", self.path)
            if m:
                try:
                    return self._responder(ver(bandeja, *((int(m[1]), int(m[2])) if m[1] else por_defecto(b=bandeja))))
                except ValueError as e:
                    return self._responder({"error": str(e)}, codigo=404)
            m = re.fullmatch(r"/api/contabilidad(?:/(20\d\d))?(?:\?hasta=(20\d\d-\d\d-\d\d))?", self.path)
            if m:
                return self._responder(contable.ver(bandeja, int(m[1]) if m[1] else año_por_defecto(bandeja), m[2] or ""))
            if self.path == "/api/contabilidad/plan":
                return self._responder(plan())
            m = re.fullmatch(r"/api/(?:contabilidad/(20\d\d)/(diario|cierre)|(deposito)/(20\d\d))", self.path)
            if m:
                try:
                    return self._responder({"diario": contable.diario, "cierre": contable.cierre, "deposito": contable.deposito}[m[2] or m[3]](bandeja, int(m[1] or m[4])))
                except contable.NoVale as e:  # este negocio no lleva eso: la página lo dice, no es un fallo
                    return self._responder({"error": str(e)})
            if self.path == "/api/portal":
                return self._responder(self._portal())
            if self.path.startswith("/api/portal/fichero/"):  # uno de los que ha mandado el cliente: se descarga, el navegador no lo abre dentro del programa
                from .portal import Portal

                if (f := Portal(bandeja).donde(unquote(self.path.removeprefix("/api/portal/fichero/")))) is None:
                    return self._responder({"error": "Ese fichero ya no está en la carpeta con ese nombre."}, codigo=404)
                return self._responder(f.read_bytes(), "application/octet-stream")
            m = re.fullmatch(r"/api/anual(?:/(20\d\d))?", self.path)
            if m:
                try:
                    return self._responder(ver_anual(bandeja, int(m[1]) if m[1] else año_por_defecto(bandeja)))
                except ValueError as e:
                    return self._responder({"error": str(e)}, codigo=404)
            m = re.fullmatch(r"/api/paginas/([0-9a-f]{24})(?:/(\d+))?", self.path)
            try:
                if m:
                    paginas = bandeja.paginas(m[1])
                    if m[2] is None:
                        f, e = bandeja.fichero(m[1]), bandeja.electronica(m[1])
                        return self._responder({"paginas": len(paginas), "esta": f.exists(), "electronica": e, "mal": no_se_ve(f) if f.exists() and not paginas else "",
                                                **({"libro": h} if (h := del_libro.hoja(bandeja, m[1])) else {}),
                                                "separable": len(paginas) > 1 and not e and tipo(f) == "pdf"})
                    hoja = paginas[int(m[2])]
                    return self._responder(hoja.read_bytes(), IMAGEN[hoja.suffix])
                m = re.fullmatch(r"/api/separar/([0-9a-f]{24})(?:/(\d{1,3}))?", self.path)  # un PDF con varias facturas
                if m:
                    if m[2] is None:
                        return self._responder(separar.ver(bandeja, m[1]))
                    return self._responder(separar.miniatura(bandeja, m[1], int(m[2])).read_bytes(), "image/png")
            except separar.NoSePuede as e:
                return self._responder({"error": str(e)}, codigo=409)
            except (KeyError, IndexError):
                pass
            self._responder({"error": "no existe"}, codigo=404)

        def _post(self):
            if self._de_fuera():
                return
            largo = self.headers.get("Content-Length", "0")
            if not largo.isdigit():  # negativo o roto: leer «-1» sería leer sin fin
                return self._responder({"error": "datos no válidos"}, codigo=400)
            if self.path == "/api/nivel":  # cómo lo quiere ver cada uno: no es del cliente, y también lo elige quien solo consulta
                try:
                    p = leer_json(self.rfile.read(min(int(largo), 1000)))
                    # el nivel dicho o, la primera vez, las dos preguntas (como en la puerta): se propone uno
                    nivel = p["nivel"] if "nivel" in p else niveles.proponer(bool(p.get("otros")), p.get("experiencia"))
                    niveles.guardar(nivel, persona, despacho)
                except (ValueError, AttributeError, TypeError):
                    return self._responder({"error": "datos no válidos"}, codigo=400)
                return self._responder({"nivel": nivel})
            if solo_ver and self.path != "/api/comprobar":  # comprobar no guarda nada: sin él, quien consulta veía la factura sin sus motivos
                return self._responder({"error": "Tu usuario solo puede consultar: no se guarda nada.", "solo_ver": True}, codigo=403)
            try:
                if self.path.partition("?")[0] == "/api/banco/extracto":
                    return self._extracto()
                m = re.fullmatch(r"/api/contabilidad/(20\d\d)/saldos", self.path)
                if m:
                    return self._saldos()
                if self.path == "/api/venir/fichero":
                    return self._dejar_de_otro()
                if self.path == "/api/ficheros":
                    return self._dejar_factura()
                p = leer_json(self.rfile.read(min(int(self.headers.get("Content-Length", 0)), MAXIMO)))
                if self.path.startswith("/api/trimestre/"):
                    return self._trimestre(self.path.removeprefix("/api/trimestre/"), p)
                if self.path.startswith("/api/emitir/"):
                    return self._emitir(self.path.removeprefix("/api/emitir/"), p)
                if self.path.startswith("/api/spfe/"):
                    return self._spfe(self.path.removeprefix("/api/spfe/"), p)
                if self.path == "/api/sii/enviar":
                    return self._enviar_sii(p)
                if self.path.startswith("/api/almacen/"):
                    return self._almacen(self.path.removeprefix("/api/almacen/"), p)
                if self.path.startswith("/api/venir/"):
                    return self._venir(self.path.removeprefix("/api/venir/"), p)
                if self.path == "/api/ficheros/meter":  # al acabar de añadirlos: las electrónicas entran ya
                    n = bandeja.meter_electronicas()
                    if apuntar:
                        apuntar("anadir_facturas", {"ficheros": int(p["ficheros"])})
                    return self._responder({"electronicas": n})
                if self.path == "/api/carpeta/abrir":
                    hechos = bandeja.carpeta / "trimestres"
                    try:  # la del negocio o, de dentro, la de lo preparado para presentar
                        carpetas.abrir(hechos if p.get("de") == "trimestres" and hechos.is_dir() else bandeja.carpeta)
                    except ValueError as e:
                        return self._responder({"error": str(e)}, codigo=409)
                    return self._responder({"ok": True})
                if self.path == "/api/tesoreria/guardar":
                    from .tesoreria import guardar as guardar_tesoreria

                    escrito = {k: str(p[k])[:20].strip() for k in ("saldo", "fecha", "colchon") if k in p}
                    if mal := next((escrito[k] for k in ("saldo", "colchon") if cantidad(escrito.get(k, "")) is None), ""):
                        return self._responder({"error": f"«{mal}» no es un importe: escríbelo con cifras, como 9.500,00."}, codigo=409)
                    if escrito.get("fecha"):  # una fecha que no existe se guardaba, y la pantalla ya no se abría
                        from .comprobar import fecha_iso
                        from .tesoreria import fecha_de_saldo

                        escrito["fecha"] = fecha_iso(escrito["fecha"])
                        if not fecha_de_saldo(escrito["fecha"]):
                            return self._responder({"error": "Esa fecha no vale para un saldo: tiene que existir y no ser posterior a hoy."}, codigo=409)
                    guardar_tesoreria(bandeja, escrito)
                    return self._responder(self._prevision())
                if self.path.startswith("/api/honorarios/"):
                    return self._cambiar_honorarios(self.path.removeprefix("/api/honorarios/"), p)
                if self.path.startswith("/api/anual/"):
                    return self._anual(self.path.removeprefix("/api/anual/"), p)
                m = re.fullmatch(r"/api/contabilidad/(20\d\d)/excel", self.path)
                if m:
                    return self._excel_contable(int(m[1]))
                m = re.fullmatch(r"/api/contabilidad/(20\d\d)/exportar", self.path)
                if m:
                    return self._exportar(int(m[1]), str(p.get("formato", "")), int(p.get("digitos") or 8))
                if self.path.startswith("/api/portal/"):
                    return self._cambiar_portal(self.path.removeprefix("/api/portal/"), p)
                m = re.fullmatch(r"/api/deposito/(20\d\d)/preparar", self.path)
                if m:
                    return self._deposito(int(m[1]), p)
                m = re.fullmatch(r"/api/(?:contabilidad/(20\d\d)/(apertura|ajustes|reparto|dato)|(deposito)/(20\d\d)/guardar)", self.path)
                if m:
                    return self._contabilidad(int(m[1] or m[4]), m[2] or m[3], p)
                m = re.fullmatch(r"/api/contabilidad/(20\d\d)/cuentas_anuales", self.path)
                if m:
                    return self._excel_cuentas_anuales(int(m[1]))
                if self.path == "/api/entregar":
                    return self._entregar()
                if self.path == "/api/presentado":  # lo que tiene su propio plazo (190, 347, 369…): solo la marca
                    si, claves = p.get("si", True) is True, list(p["claves"])[:10]
                    try:
                        if not si and p.get("seguro") is not True and (pregunta := antes_de_quitar_aparte(bandeja, int(p["año"]), claves)):
                            return self._responder({"pregunta": pregunta})
                        if not si:  # con ella se va lo que decía
                            copias.hacer(bandeja, f"antes de quitar la marca de presentado: {', '.join('renta' if c == '100' else str(c) for c in claves)} de {p['año']}")
                        presentar_aparte(bandeja, int(p["año"]), claves, si, de_nuevo=p.get("de_nuevo") is True)
                    except rectificar.NoSePuede as e:
                        return self._responder({"error": str(e)}, codigo=409)
                    if apuntar:
                        apuntar("presentado" if si else "sin_presentar", {"año": int(p["año"]), "que": claves})
                    return self._responder({"ok": True, **_inicio(bandeja)})
                if self.path == "/api/movil":  # abrir o cerrar el acceso desde el móvil; lo decide quien está delante
                    try:
                        return self._responder(movil.abrir() if p.get("abrir") else movil.cerrar())
                    except OSError as e:
                        return self._responder({"error": str(e)}, codigo=409)
                if self.path == "/api/leer":  # leer lo que falta: en este ordenador o, con un tope escrito por quien lo pide, con la API
                    from . import lectora as lectoras

                    try:
                        if p.get("descargar"):  # el modelo con que se lee aquí: lo baja Ollama, una vez
                            lectoras.DESCARGA.empezar(lectoras.modelo_local())
                            return self._responder(lectora.ver())
                        if "modelo" in p:
                            lectoras.elegir(str(p["modelo"]))
                            return self._responder(lectora.ver())
                        if p.get("dentro"):  # también las que ya están ordenadas en carpetas de dentro, donde están
                            bandeja.leer_las_de_dentro()
                            return self._responder(lectora.ver())
                        if p.get("releer"):  # las que quedaron como «no se pudo leer» vuelven a estar sin leer
                            n = bandeja.releer(p.get("reglas") is True)
                            if apuntar and n:
                                apuntar("volver_a_leer", {"ficheros": n})
                            return self._responder(lectora.ver())
                        v = lectora.empezar(str(p.get("como", "")), p.get("tope"))
                    except ValueError as e:
                        return self._responder({"error": str(e)}, codigo=409)
                    if apuntar and v["leyendo"]:
                        apuntar("leer", {"como": str(p.get("como")), "ficheros": v["total"]})
                    return self._responder(v)
                if self.path == "/api/negocio":
                    antes = Emision(bandeja).negocio()
                    try:
                        ahora = Emision(bandeja).poner_negocio(*(str(p[k]) if k in p else None for k in ("nombre", "nif")))  # solo lo que se manda, que es lo que se ha cambiado
                    except NoSePuede as e:
                        return self._responder({"error": str(e)}, codigo=409)
                    cambia = [k for k in ("nombre", "nif") if antes[k] != ahora[k]]
                    if apuntar and cambia:
                        apuntar("negocio", {"cambia": cambia})
                    return self._responder(ahora)
                if self.path in ("/api/copias/hacer", "/api/copias/volver"):
                    try:
                        hecha = copias.hacer(bandeja, "hecha a mano") if self.path.endswith("hacer") else copias.volver(bandeja, str(p.get("id", "")))
                    except copias.NoSePuede as e:
                        return self._responder({"error": str(e)}, codigo=409)
                    if apuntar:
                        apuntar("copia_" + self.path.rsplit("/", 1)[1], {"id": p.get("id", hecha)})
                    return self._responder({"hecha": hecha, "copias": copias.lista(bandeja)})
                if self.path in ("/api/propuestas/aceptar", "/api/propuestas/rechazar"):
                    return self._propuesta(self.path.rsplit("/", 1)[1], p)
                if self.path == "/api/banco/recibido":
                    return self._recibido(p)
                if self.path.startswith("/api/banco/"):
                    return self._banco(self.path.removeprefix("/api/banco/"), p)
                if self.path in ("/api/comprobar", "/api/aprobar"):
                    bandeja.fichero(str(p["id"]))  # que exista
                    d, avisos, suma = corregir(p["datos"], bandeja.negocio["nif"])
                    avisos += [{"texto": t, "campo": campo(t)} for t in bandeja.repetida(p["id"], d) + bandeja.segun_el_papel(p["id"], d)]
                    # si entretanto la ha decidido otra persona, eso es lo primero que se dice
                    if self.path == "/api/comprobar" or (avisos and not p.get("con_avisos") and p.get("visto") in (None, bandeja.una(p["id"]).get("marca", ""))):
                        return self._responder({"datos": d, "avisos": avisos, "suma": suma, "dua": "arancel" in d, "puede_ser_tique": bandeja.puede_ser_tique(p["id"], d)},
                                               codigo=200 if self.path == "/api/comprobar" else 409)
                    if (pasan := self._decidir(p, "aprobada", d)) is None:
                        return None
                elif self.path == "/api/separar":
                    try:
                        nuevos = separar.separar(bandeja, str(p["id"]), [int(x) for x in p["empiezan"]], p.get("visto"))
                    except separar.NoSePuede as e:
                        return self._responder({"error": str(e)}, codigo=409)
                    except a_la_vez.Cambiada as e:
                        return self._cambiada(e)
                    if apuntar:
                        apuntar("separar", {"id": str(p["id"]), "ficheros": len(nuevos)})
                    return self._responder({"ficheros": nuevos})
                elif self.path in ("/api/apartar", "/api/recuperar"):
                    if (pasan := self._decidir(p, "apartada" if self.path == "/api/apartar" else "revisar")) is None:
                        return None
                else:
                    return self._responder({"error": "no existe"}, codigo=404)
            except (ValueError, KeyError, TypeError, AttributeError, OverflowError):  # OverflowError: un número que no cabe en ningún sitio
                return self._responder({"error": "datos no válidos"}, codigo=400)
            self._responder({"pasan": pasan, "marca": bandeja.una(str(p["id"])).get("marca", "")})  # `marca`: cómo queda, para poder deshacerlo si sigue así

        def _fichero(self, largo):
            """El que se manda, entero. Si se cierra la página a la mitad llega lo que dio tiempo, y entraba así: media factura, o un extracto con el último importe sin sus últimas cifras."""
            crudo = self.rfile.read(largo)
            if len(crudo) != largo:
                raise ValueError("no ha llegado entero")
            return crudo

        def _nombre(self, quien):
            return _personas(despacho).get(quien, {}).get("nombre") or quien

        def _cambiada(self, e, datos=None):
            """Otra persona ha decidido esa factura desde que se abrió la página: quién, cuándo y qué puso, y cómo está ahora."""
            return self._responder({"error": a_la_vez.de_factura(e, datos, bandeja.persona, self._nombre), "cambiada": e.ahora}, codigo=409)

        def _decidir(self, p, estado, d=None):
            """Aprobar, apartar o volver a revisar una factura, si sigue como la tenía delante quien lo pide («visto»). Devuelve las que ahora pasan solas, o None
            si no lo estaba y ya se ha contestado."""
            i, visto = str(p["id"]), p.get("visto")
            antes = bandeja.una(i)
            try:
                pasan = bandeja.decidir(i, estado, d, visto=visto)
            except a_la_vez.Cambiada as e:
                return self._cambiada(e, d)
            if apuntar and visto in (None, antes.get("marca", "")):  # si no, ya estaba así: lo había hecho otra
                que = {"apartada": "apartar", "revisar": "recuperar"}.get(estado) or ("corregir" if antes["estado"] == "aprobada" else "aprobar")
                cambia = a_la_vez.cambia(antes["datos"], d) if d else []
                apuntar(que + "_factura", {"id": i} | ({"cambia": cambia} if cambia else {}))
            return pasan

        def _escrito(self, donde):
            """Al registro del despacho, que se ha escrito en ese trimestre o en ese apartado del año. Se guarda solo a cada momento: va una línea por cada rato, y otra si se
            vuelve después de `PAUSA` segundos."""
            clave, ahora = json.dumps(donde, sort_keys=True), time.monotonic()
            if apuntar and (clave not in escrito or ahora - escrito[clave] > PAUSA):
                apuntar("escribir", donde)
            escrito[clave] = ahora

        def _emitido(self, que, *numeros):
            """Al registro del despacho, quién ha emitido, rectificado o anulado algo en nombre del cliente, y cuál es. Ya está hecho: si el registro falla, no puede
            parecer que no, que se emitiría otra vez."""
            como = {"nueva": "emitir_factura", "rectificar": "rectificar_factura", "anular": "anular_factura", "corregir": "corregir_emitida", "recuperar-iva": "recuperar_iva",
                    "recibo": "emitir_recibo", "recibo-anular": "anular_recibo"}[que]
            try:
                for n in numeros if apuntar else ():
                    apuntar(como, {"numero": n})
            except OSError as e:
                fallos.apuntar(e, "pantalla registro")

        def _extracto(self):
            largo = int(self.headers.get("Content-Length", 0))
            if largo > 20_000_000:
                self.close_connection = True
                return self._responder({"error": "Ese fichero es demasiado grande para ser un extracto."}, codigo=409)
            # «?misma=si|no» o la cuenta que es: lo que contesta la persona cuando no se sabe si el extracto es de una que ya está
            misma = parse_qs(self.path.partition("?")[2], keep_blank_values=True).get("misma", [None])[0]
            self._meter_extracto(unquote(self.headers.get("X-Nombre", "extracto")), self._fichero(largo), misma)

        def _meter_extracto(self, nombre, crudo, misma, portal=None):
            """`portal`: el del cliente, si lo ha mandado él."""
            misma = {"si": True, "no": False}.get(misma, misma)
            try:
                hecho = banco.meter(nombre, crudo, misma=misma)
            except Duda as e:  # no se ha añadido nada: la pantalla pregunta y lo vuelve a mandar con la respuesta
                return self._responder({"error": str(e), "duda": "cuenta", "cuentas": e.cuentas}, codigo=409)
            except NoSeEntiende as e:
                return self._responder({"error": str(e) + (" Si no es un extracto, pulsa «No hace falta»." if portal else "")}, codigo=409)
            if portal and not hecho["nuevos"]:  # todo estaba ya, y entonces el banco no apunta el extracto: que no siga esperando
                portal.visto(nombre)
            self._responder({"hecho": hecho, **banco.ver()})

        def _recibido(self, p):
            """Un extracto que ha mandado el cliente por su portal: lo añade o, con «visto», deja de esperarlo (no lo es, o no hace falta)."""
            from .portal import Portal

            suyo, fichero = Portal(bandeja), str(p["fichero"])
            if p.get("visto") is True:
                suyo.visto(fichero)
                return self._responder(banco.ver())
            if (f := suyo.donde(fichero)) is None:
                return self._responder({"error": "Ese fichero ya no está en la carpeta «Del cliente»."}, codigo=409)
            # con el nombre que tiene en la carpeta: por él se sabe después que está añadido (`portal.recibidos`)
            self._meter_extracto(fichero, f.read_bytes(), None if p.get("misma") is None else str(p["misma"]), suyo)

        def _banco(self, que, p):
            detalle = {"id": int(p["id"])} if "id" in p else {}
            if que in ("unir", "cobrar", "rechazar", "entrada", "no_lleva", "recibo", "abono", "deshacer"):
                if not self._movimiento(que, int(p["id"]), p):
                    return None
            elif que == "quitar":  # se va con lo decidido sobre sus movimientos: antes, una copia
                copias.hacer(bandeja, "antes de quitar un extracto del banco")
                banco.quitar(int(p["id"]))
            elif que == "aparte":
                banco.pagada_aparte(str(p["que"]), bool(p["si"]))
            else:
                return self._responder({"error": "no existe"}, codigo=404)
            if apuntar:
                apuntar("banco_" + que, detalle)
            self._responder(banco.ver())

        def _movimiento(self, que, i, p):
            """Lo que alguien decide de un movimiento, si sigue como lo tenía delante («visto»). Devuelve si se ha hecho; si no, ya se ha contestado cómo está."""
            from .honorarios import NoSe

            suyo = banco.viendo(p.get("visto"))
            try:
                if que in ("unir", "cobrar"):
                    if getattr(suyo, que)(i, [str(x) for x in p["facturas"]], bool(p.get("con_diferencia")), *([bool(p.get("enteras"))] if que == "unir" else [])):
                        return True
                    if "visto" not in p:
                        return bool(self._responder({"error": "no suman"}, codigo=409))
                    suyo.sin_cambiar(i)
                    dicho = ("Esas facturas ya no suman lo mismo que el movimiento: puede que alguien haya dicho entretanto que las paga otro, o que haya cambiado "
                             "alguna. No se ha guardado: míralo otra vez.")
                else:
                    {"rechazar": lambda: suyo.rechazar(i, p["facturas"]), "entrada": lambda: suyo.entrada(i, p["clase"]), "no_lleva": lambda: suyo.no_lleva(i, p["gasto"]),
                     "recibo": lambda: suyo.recibo(i, str(p["recibo"]), str(p["remesa"])), "abono": lambda: suyo.abono(i, str(p["remesa"])), "deshacer": lambda: suyo.deshacer(i)}[que]()
                    return True
            except (NoEsGasto, NoSe) as e:
                return bool(self._responder({"error": str(e)}, codigo=409))
            except a_la_vez.Cambiada as e:
                dicho = a_la_vez.quien_y_cuando(e, bandeja.persona, self._nombre, dicha(e.ahora)) + ". No se ha guardado lo tuyo: míralo antes."
            except KeyError:
                if "visto" not in p:
                    raise
                dicho = "Ese movimiento, o alguna de esas facturas, ya no está como cuando abriste la página. No se ha guardado: míralo otra vez."
            self._responder({"error": dicho, "cambiado": i, **banco.ver()}, codigo=409)
            return False

        def _propuesta(self, que, p):
            from .propuestas import NoSePuede, Propuestas

            try:
                if que == "aceptar":  # la copia, solo si se va a aplicar: una ya decidida, caducada o con avisos por confirmar no gasta una
                    r = Propuestas(bandeja).aceptar(int(p["id"]), bool(p.get("con_avisos")), por=persona,
                                                    antes=lambda: copias.hacer(bandeja, f"antes de aceptar la propuesta {p.get('id')}"))
                else:
                    Propuestas(bandeja).rechazar(int(p["id"]), str(p.get("nota", "")), por=persona)
                    r = {"hecho": True}
            except NoSePuede as e:
                if apuntar:
                    apuntar(f"{que}_propuesta", {"id": p.get("id"), "resultado": "no se pudo"})
                return self._responder({"error": str(e)}, codigo=409)
            if apuntar and r.get("hecho"):
                apuntar(f"{que}_propuesta", {"id": p.get("id")})
            return self._responder(r)

        def _contabilidad(self, año, que, p):
            """Guarda un apartado de «Contabilidad» y devuelve la página como queda (de los datos del depósito, lo suyo)."""
            try:
                {"apertura": contable.guardar_apertura, "ajustes": contable.guardar_ajustes, "reparto": contable.guardar_reparto, "dato": contable.poner_dato,
                 "deposito": contable.guardar_deposito}[que](bandeja, año, p)
            except contable.Cambiado as e:
                return self._responder({"error": str(e), "version": e.version}, codigo=409)
            except contable.NoVale as e:
                return self._responder({"error": str(e)}, codigo=409)
            self._escrito({"año": año, "que": que})
            return self._responder(contable.deposito(bandeja, año) if que == "deposito" else contable.ver(bandeja, año))

        def _portal(self, enlace=None):
            from .portal import Portal, sugerencias

            x = Portal(bandeja)
            resueltas = 0 if solo_ver else x.repasar()  # quien solo consulta no cambia nada: tampoco al mirar
            d = x.leer()
            e = d.get("enlace") or {}
            sin_leer = sum(1 for _ in bandeja.nuevas())
            return {"negocio": bandeja.negocio["nombre"], "activo": bool(e), "creado": e.get("creado", ""), "base": e.get("base", ""), "enlace": enlace,
                    "peticiones": d["peticiones"][::-1], "subidas": x.mandado({r["fichero"] for r in banco.recibidos()}), "sugerencias": sugerencias(bandeja), "sin_leer": sin_leer,
                    "resueltas": resueltas, "mensaje": x.mensaje(_firma(bandeja, despacho))}

        def _cambiar_portal(self, que, p):
            from .portal import Portal

            x = Portal(bandeja)
            try:
                if que == "enlace":
                    url = x.enlace_nuevo(p.get("base"))
                    if apuntar:
                        apuntar("portal_enlace", {})
                    return self._responder(self._portal(enlace=url))
                if que == "anular":
                    x.anular()
                elif que == "pedir":
                    x.pedir(p.get("texto"), f"persona:{persona}" if persona else "persona", p.get("clave"))
                elif que == "pedir_todo":  # lo que sugiere el programa, de una vez: lo decide la persona al pulsar
                    from .portal import sugerencias

                    for s_ in sugerencias(bandeja):
                        x.pedir(s_["texto"], f"persona:{persona}" if persona else "persona", s_["clave"])
                elif que == "cerrar":
                    x.cerrar(int(p["id"]))
                else:
                    return self._responder({"error": "no existe"}, codigo=404)
            except ValueError as e:
                return self._responder({"error": str(e)}, codigo=409)
            if apuntar:
                apuntar(f"portal_{que}", {k: p[k] for k in ("id",) if k in p})
            return self._responder(self._portal())

        def _deposito(self, año, p):
            """Prepara el ZIP y la certificación. Con algo por mirar en ese año, solo si la persona lo confirma (`con_pendientes`)."""
            from .deposito import Incompleto, Pendiente, preparar
            from .partidas import NoSeLleva

            if año not in AÑOS:
                raise ValueError(año)
            salida = bandeja.carpeta / "trimestres"
            carpeta_privada(salida)
            try:
                r = preparar(bandeja, año, salida, con_pendientes=p.get("con_pendientes") is True)
            except Pendiente as e:
                return self._responder({"error": "Antes del depósito queda algo por mirar que puede cambiar las cuentas.", "pendiente": e.cosas}, codigo=409)
            except (Incompleto, NoSeLleva) as e:
                return self._responder({"error": str(e)}, codigo=409)
            return self._responder({"carpeta": str(salida), "zip": r["zip"].name, "huella": r["huella"], "certificacion": r["certificacion"].name})

        def _excel_cuentas_anuales(self, año):
            from .cuentas_anuales import excel, preparar
            from .partidas import NoSeLleva

            if año not in AÑOS:
                return self._responder({"error": "año no válido"}, codigo=404)
            try:
                ca = preparar(bandeja, año)
            except NoSeLleva as e:
                return self._responder({"error": str(e)}, codigo=409)
            salida = bandeja.carpeta / "trimestres"
            carpeta_privada(salida)
            f = excel(salida / f"Cuentas anuales {año}.xlsx", ca)
            return self._responder({"carpeta": str(f.parent), "fichero": f.name})

        def _excel_contable(self, año):
            from . import partidas as P
            from .partidas_excel import excel

            if año not in AÑOS:
                return self._responder({"error": "año no válido"}, codigo=404)
            try:
                r = P.llevar(bandeja, año)
            except P.NoSeLleva as e:
                return self._responder({"error": str(e)}, codigo=409)
            salida = bandeja.carpeta / "trimestres"
            carpeta_privada(salida)
            f = excel(salida / f"Contabilidad {año}.xlsx", r)
            return self._responder({"carpeta": str(f.parent), "fichero": f.name})

        def _conservar(self):
            from .conservar import entregas, plazo

            p = plazo(bandeja)
            return {"hasta": p["hasta"].isoformat() if p["hasta"] else "", "avisos": p["avisos"],
                    "entregas": [{"cuando": e["cuando"], "fichero": e["fichero"]} for e in entregas(bandeja)]}

        def _entregar(self):
            """Todo lo del cliente en un ZIP junto a su carpeta (fuera de ella), para dárselo."""
            from .conservar import NoSePuede, entregar

            base = f"{bandeja.carpeta.name} - entrega {date.today().isoformat()}"
            destino = next(bandeja.carpeta.parent / (base + (f" ({i})" if i else "") + ".zip") for i in range(1000)
                           if not (bandeja.carpeta.parent / (base + (f" ({i})" if i else "") + ".zip")).exists())
            try:
                r = entregar(bandeja, destino)
            except (NoSePuede, OSError) as e:
                return self._responder({"error": f"No se ha podido hacer la entrega: {e}"}, codigo=409)
            if apuntar:
                apuntar("entregar", {"ficheros": r["ficheros"]})
            return self._responder({"fichero": r["fichero"].name, "carpeta": str(r["fichero"].parent), "ficheros": r["ficheros"],
                                    "sha256": r["sha256"], **self._conservar()})

        def _exportar(self, año, formato, digitos):
            from . import partidas as P
            from .enlace import exportar

            if año not in AÑOS or formato not in ("sage50", "excel"):
                return self._responder({"error": "no existe"}, codigo=404)
            try:
                f, asientos, apuntes = exportar(bandeja, año, formato, digitos)
            except (P.NoSeLleva, ValueError) as e:
                return self._responder({"error": str(e)}, codigo=409)
            return self._responder({"carpeta": str(f.parent), "fichero": f.name, "asientos": asientos, "apuntes": apuntes})

        def _dejar_de_otro(self):
            """Un libro o un justificante de otro programa: se mira qué es, y nada se guarda hasta que se traiga."""
            from .venir import MAXIMO

            largo = int(self.headers.get("Content-Length", 0))
            if largo > MAXIMO:
                self.close_connection = True
                return self._responder({"error": "Ese fichero es demasiado grande para ser un libro o un justificante."}, codigo=409)
            crudo = self._fichero(largo)
            try:
                venida.dejar(unquote(self.headers.get("X-Nombre", "fichero")), crudo)
            except ValueError as e:
                return self._responder({"error": str(e)}, codigo=409)
            return self._responder({"ok": True})

        def _dejar_factura(self):
            largo = int(self.headers.get("Content-Length", 0))
            if largo > carpetas.MAXIMO:
                self.close_connection = True
                return self._responder({"error": "es demasiado grande para ser una factura."}, codigo=409)
            try:
                hecho = carpetas.dejar(bandeja, unquote(self.headers.get("X-Nombre", "")), self._fichero(largo))
            except carpetas.NoVale as e:
                return self._responder({"error": str(e)}, codigo=409)
            return self._responder(hecho)

        def _venir(self, que, p):
            """Traer lo de otro programa (`venir`): decir de qué es un libro o cómo es el negocio, quitar un fichero o traerlo todo."""
            sustituir = p.get("sustituir") is True
            if que == "decir":
                venida.decir(str(p["id"]), str(p["de"]))
            elif que == "como":
                venida.decir_como(str(p["campo"]), str(p["valor"]))
            elif que == "quitar":
                venida.quitar(str(p["id"]) if p.get("id") else None)
            elif que == "traer":
                try:
                    hecho = venida.traer(sustituir)
                except Viejo:
                    return self._responder({"error": "Los datos del trimestre han cambiado en otra ventana mientras se traía. No se ha traído nada: vuelve a pulsar."}, codigo=409)
                except ValueError as e:  # un justificante que no puede ser: nada se ha tocado
                    return self._responder({"error": str(e)}, codigo=409)
                if apuntar:
                    apuntar("traer_de_otro_programa", {k: hecho[k] for k in ("ingresos", "otros", "traidas", "cambiadas", "bienes")} | {"trimestres": len(hecho["trimestres"])})
            elif que == "deshacer":
                try:
                    venida.deshacer()
                except (ValueError, copias.NoSePuede) as e:
                    return self._responder({"error": str(e)}, codigo=409)
                if apuntar:
                    apuntar("deshacer_lo_de_otro_programa", {})
            else:
                return self._responder({"error": "no existe"}, codigo=404)
            return self._responder(venida.ver(sustituir))

        def _saldos(self):
            """Lee un balance de otro programa y devuelve las líneas de la apertura para revisarlas: no guarda nada."""
            from .enlace import NoSeEntiende, leer_balance

            largo = int(self.headers.get("Content-Length", 0))
            if largo > 5_000_000:
                self.close_connection = True
                return self._responder({"error": "Ese fichero es demasiado grande para ser un balance."}, codigo=409)
            crudo = self._fichero(largo)
            try:
                filas, gastos, avisos = leer_balance(unquote(self.headers.get("X-Nombre", "balance")), crudo)
            except NoSeEntiende as e:
                return self._responder({"error": f"No se entiende el balance: {e}"}, codigo=409)
            except Exception:  # un Excel roto o que no lo es
                return self._responder({"error": "No se puede abrir ese fichero como Excel o CSV."}, codigo=409)
            return self._responder({"filas": filas, "anterior": gastos, "avisos": avisos})

        def _declaracion(self):
            from .declaracion import TITULO, apartados, que_falta, suscrita

            from .version import novedades

            return {"version": VERSION, "titulo": TITULO, "apartados": apartados(), "falta": que_falta(), "suscrita": suscrita(),
                    "cambios": [{"version": v, "fecha": f, "cambios": list(c)} for v, f, c in novedades()]}

        def _almacen(self, que, p):
            from .almacen import Almacen, NoSe, resumen_json

            a = Almacen(bandeja)
            try:
                if que == "articulo":
                    a.poner(p.get("articulo") or {}, p.get("viejo") or None, p.get("visto"))
                elif que == "quitar":
                    a.quitar(str(p.get("codigo", "")))
                elif que == "entrada":
                    a.entrada(p.get("entrada") or {}, date.today())
                elif que == "borrar":
                    a.borrar_entrada(int(p["n"]))
                else:
                    return self._responder({"error": "no existe"}, codigo=404)
            except NoSe as x:
                return self._responder({"error": str(x)}, codigo=409)
            except a_la_vez.Otra as x:
                return self._responder({"error": str(x), "otra": True, **resumen_json(a)}, codigo=409)
            return self._responder(resumen_json(a))

        def _sii(self, año=None, hecho=None):
            """Lo pendiente del SII de un año (por defecto, el último con SII, sin pasar del de hoy) y lo último que respondió la AEAT."""
            from datetime import date as _date, timedelta

            from .sii import Suministro, dicho, sin_poder_mandar

            su = Suministro(bandeja)
            # hasta el 15 de enero lo que corre prisa es lo de diciembre (art. 69 bis del Reglamento del IVA); el año que viene ya lleva
            # el SII sin haber empezado (`empezar`)
            hoy = (_date.today() - timedelta(days=15)).year
            años = [a for a in AÑOS if a <= max(hoy, _date.today().year) and su.desde(a)] or [min(max(AÑOS), _date.today().year)]
            año = año if año in AÑOS else max([a for a in años if a <= hoy] or años)
            desde = su.desde(año)
            p = su.pendiente(año) if desde else {"A0": [], "A1": [], "baja": [], "al_dia": 0, "bloqueados": [], "sin_numero": []}
            pend = [{"accion": k, "libro": r["libro"], "fecha": r["fecha"], "numero": dicho(r), "nombre": r.get("nombre", ""),
                     "total": r.get("total"), "plazo": r.get("plazo", "")} for k in ("A0", "A1", "baja") for r in p[k]]
            avisos = sin_poder_mandar(p["bloqueados"])
            avisos += [f"Sin número de factura, que el SII necesita: {x}" for x in p["sin_numero"][:20]]
            meses = ("enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre", "noviembre", "diciembre")
            return {"negocio": bandeja.negocio["nombre"], "año": año, "años": sorted(set(años) | {año}), "desde": meses[desde[1] - 1] if desde else "",
                    "al_dia": p["al_dia"], "pendientes": pend, "avisos": avisos, "respuestas": [f | {"numero": dicho(f)} for f in su.filas()[-30:][::-1]],
                    "desbloqueado": enviador.estado()["desbloqueado"], "entorno": Emision(bandeja).ajustes["entorno"], "hecho": hecho or []}

        def _enviar_sii(self, p):
            """Manda lo pendiente del SII con el certificado desbloqueado en «Emitir». Es una presentación ante Hacienda: lo pide una persona."""
            from .sii import Suministro

            if not enviador.estado()["desbloqueado"]:
                return self._responder({"error": "Para enviar, desbloquea antes el certificado en «Emitir»."}, codigo=409)
            año = int(p.get("año", 0))
            su = Suministro(bandeja)
            if año not in AÑOS or not su.desde(año):
                return self._responder({"error": f"En {año} no se lleva el SII."}, codigo=409)
            from .version import Caducada

            try:
                hecho = su.enviar(año, enviador.ctx)
            except Caducada as x:
                return self._responder({"error": str(x)}, codigo=409)
            if apuntar and hecho:
                apuntar("enviar_sii", {"año": año})
            return self._responder(self._sii(año, [{k: h[k] for k in ("libro", "accion", "enviados", "estado", "error")} for h in hecho]))

        def _recibidas_spfe(self):
            from .buzon_spfe import Buzon

            buzon = Buzon(bandeja)
            ultima = buzon.ultima_consulta()
            return {"negocio": bandeja.negocio["nombre"], "facturas": buzon.facturas(), "ultima": ultima.isoformat() if ultima else "",
                    "desbloqueado": enviador.estado()["desbloqueado"], "entorno": Emision(bandeja).ajustes["entorno"]}

        def _spfe(self, que, p):
            """Consultar, descargar y comunicar pago o rechazo, con el certificado desbloqueado en «Emitir»."""
            from .buzon_spfe import Buzon

            buzon = Buzon(bandeja)
            try:
                if not enviador.estado()["desbloqueado"]:
                    raise NoSePuede("Para hablar con la SPFE, desbloquea antes el certificado en «Emitir».")
                if que == "consultar":
                    r = buzon.consultar(enviador.ctx, str(p.get("desde", ""))[:10], str(p.get("hasta", ""))[:10])
                elif que == "descargar":
                    r = {"ficheros": buzon.descargar(enviador.ctx)}
                elif que == "comunicar":
                    c = lambda k: (str(p[k])[:20] if p.get(k) else None)  # noqa: E731
                    r = buzon.comunicar(str(p.get("nif", "")), str(p.get("numserie", "")), str(p.get("fecha", "")), str(p.get("que", "")),
                                        enviador.ctx, c("cuando"), c("vencimiento"), c("motivo"))
                else:
                    return self._responder({"error": "no existe"}, codigo=404)
            except NoSePuede as x:
                return self._responder({"error": str(x)}, codigo=409)
            return self._responder({**self._recibidas_spfe(), "respuesta": r})

        def _emitidas(self):
            h = _honorarios(bandeja, despacho)
            return _para_emitir(bandeja, enviador) | ({"en_remesa": h.en_remesas()} if h else {})

        def _enviar_ya(self):
            """Lo recién registrado sale en el momento si se puede; si la AEAT pide esperar, lo manda solo el vigilante en cuanto toque."""
            try:
                enviador.enviar()
            except Exception as x:  # noqa: BLE001 (sin red: queda apuntado y se reintenta solo)
                enviador.ultimo = {"estado": "", "error": f"No se ha podido enviar: {x}", "mal": []}

        def _raro(self, e, raro, p):
            """Si en lo que se va a emitir hay algo que casi siempre es un descuido (`raro()`, de `Emision.raro`) y no se ha dicho que está bien («seguro»), se
            contesta con ello y no se emite: la pantalla lo enseña y pide otra pulsación. También, desde la pantalla, si es la primera de prueba de la carpeta."""
            if p.get("seguro") is True:
                return False
            if not (raro := [x for x in (p.get("seguro") is False and e.primera_de_prueba(), *raro()) if x]):
                return False
            self._responder({"error": " ".join(raro), "raro": raro}, codigo=409)
            return True

        def _emitir(self, que, p):
            e = Emision(bandeja)
            try:
                if que == "ajustes":
                    a = p["ajustes"]
                    if not isinstance(a, dict):
                        raise ValueError
                    for k, dicho in (("certificado", "el certificado"), ("clave", "la clave privada")):  # una ruta, no la contraseña
                        ruta = str(a.get(k, "")).strip()
                        if ruta and not carpetas.ruta(ruta).is_file():
                            raise NoSePuede(f"No hay ningún fichero donde dice {dicho}: escribe dónde está, con su nombre (la contraseña no va "
                                            "ahí, se pide al desbloquear). No se ha guardado.")
                    # solo lo que se manda, que es lo que se ha cambiado: lo que no se admite no deja sin guardar lo demás, ni una pestaña pisa lo de otra
                    e.ajustes = {**({"direccion": str(a["direccion"])[:200].strip()} if "direccion" in a else {}), **({"hosteleria": bool(a["hosteleria"])} if "hosteleria" in a else {}),
                                 **({"entorno": "produccion" if a["entorno"] == "produccion" else "pruebas"} if "entorno" in a else {}),
                                 **({"con_iva": [t for t in ("F1", "F2") if t in a["con_iva"]]} if isinstance(a.get("con_iva"), list) else {}),
                                 **{k: str(carpetas.ruta(a[k]))[:300] if str(a[k] or "").strip() else "" for k in ("certificado", "clave") if k in a},
                                 **{k: str(a[k])[:60].strip() for k in ("plazo", "iban") if k in a}}
                elif que in ("nueva", "rectificar", "anular", "corregir", "recuperar-iva"):
                    enviador.puede_registrar()
                    if que in ("nueva", "rectificar"):
                        factura = e.de_rectificativa(str(p["numserie"]), p["lineas"], str(p.get("motivo", ""))[:500], p.get("con_iva") is True) if que == "rectificar" \
                            else e.de_rectificativa_de_otro(p["factura"]) if p["factura"].get("rectifica") else p["factura"]
                        if self._raro(e, lambda: e.raro(e.calcular(factura)), p):
                            return None
                        hecha = e.emitir(factura)
                    elif que == "recuperar-iva":  # de lo que no se ha cobrado
                        hecha = impagos.recuperar(bandeja, str(p["numserie"]), str(p.get("motivo") or ""), p.get("reclamada") is True, p.get("libre") is True,
                                                  str(p.get("boe") or "")[:10])
                    elif que == "anular":
                        hecha = None
                        e.anular(str(p["numserie"]))
                    else:
                        c = p.get("cliente") or {}
                        hecha = None
                        e.corregir(str(p["numserie"]), {k: str(c.get(k, ""))[:200] for k in ("nombre", "nif", "pais", "direccion")})
                    self._emitido(que, hecha["numserie"] if hecha else str(p["numserie"]))
                    self._enviar_ya()
                    return self._responder({**self._emitidas(), **({"hecha": hecha["numserie"]} if hecha else {})})
                elif que == "cobrada":  # una persona dice que se ha cobrado, de una forma que no sale en el banco
                    cobros.apuntar(bandeja, str(p["numserie"]), str(p.get("fecha") or ""), p.get("importe"), str(p.get("medio") or ""))
                elif que == "cobro-quitar":
                    cobros.quitar(bandeja, int(p["n"]))
                elif que == "cobradas-hasta":
                    if not cobros.fecha_iso(str(p.get("fecha") or "")):  # antes de la copia
                        raise NoSePuede("Escribe hasta qué día.")
                    copias.hacer(bandeja, "antes de dar por cobradas las facturas viejas")
                    return self._responder({"hechas": cobros.cobradas_hasta(bandeja, str(p["fecha"])), **self._emitidas()})
                elif que == "fondo":  # una provisión de fondos o un suplido (`fondos`): apuntarlo o corregirlo
                    if not isinstance(p.get("fondo"), dict):
                        raise ValueError
                    if p.get("id"):
                        fondos.cambiar(bandeja, str(p["id"]), p["fondo"], visto=p.get("visto"))
                    else:
                        fondos.apuntar(bandeja, p["fondo"])
                elif que == "fondo-quitar":
                    fondos.quitar(bandeja, str(p["id"]), p.get("visto"))
                elif que == "fondo-cerrar":  # lo que queda se acaba sin factura
                    fondos.cerrar(bandeja, str(p["id"]), str(p.get("fecha") or ""), str(p.get("medio") or ""), visto=p.get("visto"))
                elif que == "fondo-reabrir":
                    fondos.reabrir(bandeja, str(p["id"]))
                elif que == "recibo":  # el de una compra a un agricultor o a un ganadero: lo hace quien compra (`agrarios`)
                    if not isinstance(p.get("recibo"), dict):
                        raise ValueError
                    self._emitido(que, numero := agrarios.hacer(bandeja, p["recibo"])["numserie"])
                    return self._responder({"hecha": numero, **self._emitidas()})
                elif que == "recibo-anular":
                    agrarios.anular(bandeja, str(p["numserie"]))
                    self._emitido(que, str(p["numserie"]))
                elif que == "recordatorio":
                    return self._responder({"texto": cobros.recordatorio(bandeja, str(p["numserie"]))})
                elif que == "facturae":  # la factura en Facturae para FACe u otra empresa: firmada aquí o para firmarla fuera
                    d3 = p.get("dir3")
                    xml = e.facturae(str(p["numserie"]), {k: str(v)[:20] for k, v in d3.items()} if isinstance(d3, dict) else None,
                                     str(p.get("contraseña", "")), bool(p.get("firmar", True)))
                    return self._responder(xml, "application/xml")
                elif que == "spfe":  # la solución pública de facturación electrónica, con el certificado ya desbloqueado
                    if not enviador.estado()["desbloqueado"]:
                        raise NoSePuede("Para hablar con la SPFE, desbloquea antes el certificado, abajo a la derecha.")
                    n, accion, ctx = str(p.get("numserie", "")), p.get("accion"), enviador.ctx
                    if accion == "validar":
                        r = e.spfe_validar(n, ctx)
                    elif accion == "enviar":
                        r = e.spfe_enviar([n], ctx)
                    elif accion == "anular":
                        r = e.spfe_anular(n, str(p.get("motivo", ""))[:500], ctx)
                    elif accion == "estado":
                        r = e.spfe_estado(n, str(p.get("como", "")), str(p.get("fecha", "")), ctx)
                    else:
                        return self._responder({"error": "no existe"}, codigo=404)
                    return self._responder({**self._emitidas(), "spfe_respuesta": r})
                elif que.startswith(("presupuesto", "recurrente")):  # presupuestos y facturas que se repiten (`presupuestos`)
                    from .presupuestos import Presupuestos

                    pr = Presupuestos(bandeja)
                    numero, visto = str(p.get("numero", ""))[:20], p.get("visto")
                    if que == "presupuesto":
                        if numero:
                            pr.cambiar(numero, p.get("factura"), str(p.get("validez") or "") or None, visto=visto)
                        else:
                            numero = pr.crear(p.get("factura"), str(p.get("validez") or "") or None)
                        return self._responder({**self._emitidas(), "hecha": numero})
                    elif que == "presupuesto-estado":
                        pr.marcar(numero, str(p.get("estado", "")), visto)
                    elif que == "presupuesto-borrar":
                        pr.borrar(numero, visto)
                    elif que == "presupuesto-facturar":
                        enviador.puede_registrar()
                        if self._raro(e, lambda: e.raro(e.calcular(pr.por_facturar(numero, str(p.get("fecha_operacion") or ""), p.get("con_fondos") is True, visto))), p):
                            return None
                        f = pr.facturar(numero, str(p.get("fecha_operacion") or ""), con_fondos=p.get("con_fondos") is True, visto=visto)
                        self._emitido("nueva", f["numserie"])
                        self._enviar_ya()
                        return self._responder({**self._emitidas(), "hecha": f["numserie"]})
                    elif que == "recurrente":
                        i = p.get("id")
                        pr.poner_recurrente(p.get("nombre"), p.get("factura"), str(p.get("periodo", "")), str(p.get("desde", "")),
                                            str(p.get("hasta") or ""), bool(p.get("activa", True)), bool(p.get("con_periodo", True)),
                                            int(i) if i not in (None, "") else None, visto=visto)
                    elif que == "recurrente-quitar":
                        pr.quitar_recurrente(int(p["id"]), visto)
                    elif que == "recurrentes-emitir":
                        enviador.puede_registrar()
                        cuales = [(int(i), str(k)) for i, k in p.get("cuales") or []]
                        if self._raro(e, lambda: [f"{x['nombre']}: {r}" for x in pr.por_emitir() if (x["id"], x["periodo"]) in cuales for r in x["raro"]], p):
                            return None
                        hecho = pr.emitir_recurrentes(cuales, vistas={int(i): str(m) for i, m in (visto or {}).items()})
                        mal = [r for _, _, r in hecho if not re.fullmatch(r"[A-Z]{1,2}20\d\d-\d{5}", r)]
                        self._emitido("nueva", *(r for _, _, r in hecho if r not in mal))
                        self._enviar_ya()
                        if mal and len(mal) == len(hecho):
                            raise NoSePuede(mal[0])
                        return self._responder({**self._emitidas(), "hecho": [list(h) for h in hecho]})
                    else:
                        return self._responder({"error": "no existe"}, codigo=404)
                elif que == "desbloquear":
                    enviador.desbloquear(str(p.get("contraseña", "")))
                    enviador.comprobar_hora()
                elif que == "bloquear":
                    enviador.bloquear()
                elif que == "enviar":
                    if not enviador.estado()["desbloqueado"]:
                        raise NoSePuede("Primero desbloquea el certificado.")
                    if enviador.enviar() is None and enviador.estado()["espera"]:
                        raise NoSePuede(f"La AEAT pide esperar {enviador.estado()['espera']} s entre envíos: se enviará solo.")
                else:
                    return self._responder({"error": "no existe"}, codigo=404)
            except NoSePuede as x:
                return self._responder({"error": str(x)}, codigo=409)
            except a_la_vez.Otra as x:  # lo ha cambiado otra persona: la página se pone al día, y lo escrito en ella se queda
                return self._responder({"error": str(x), "otra": True, **self._emitidas()}, codigo=409)
            self._responder(self._emitidas())

        def _prevision(self):
            from .tesoreria import prevision

            return {"negocio": bandeja.negocio["nombre"], "escrito": bandeja.tesoreria, **(p := prevision(bandeja, a_mano=bandeja.tesoreria)),
                    "avisos_llanos": [niveles.aviso(x) for x in p["avisos"]]}

        def _cambiar_honorarios(self, que, p):
            from .honorarios import NoSe

            h = _honorarios(bandeja, despacho)
            if h is None:
                return self._responder({"error": "Esta carpeta no es la del despacho."}, codigo=404)
            quien = bandeja.quien()
            try:
                if que == "poner":
                    clave, escrito, desde = str(p["clave"]), p.get("honorarios") or {}, str(p.get("importe_desde") or "")
                    if pregunta := h.pregunta(clave, escrito, importe_desde=desde, seguro=p.get("seguro") is True, visto=p.get("visto")):
                        return self._responder({"error": pregunta["texto"], "pregunta": pregunta}, codigo=409)
                    h.poner(clave, escrito, importe_desde=desde, visto=p.get("visto"))
                elif que == "emitir":
                    enviador.puede_registrar()  # como en «Emitir»: en producción, solo con el certificado desbloqueado, y sale en el momento
                    hecho = h.emitir([(str(c), str(q)) for c, q in p["cuales"]], quien=quien, vistas=p.get("visto"))
                    self._enviar_ya()
                    return self._responder(h.ver() | {"hecho": [{"clave": c, "periodo": q, "resultado": r} for c, q, r in hecho]})
                elif que == "cobrar":
                    h.cobrar(str(p["numserie"]), str(p.get("fecha") or ""), quien=quien)
                elif que == "del-banco":  # la entrada que se propone como su cobro: se dice en el banco, y aquí se lee de allí
                    if not banco.viendo(str(p.get("visto") or "")).cobrar(int(p["movimiento"]), [str(x) for x in p["facturas"]]):
                        raise NoSe("Esa entrada ya no es del importe de lo que queda por cobrar: míralo en «Banco».")
                    if apuntar:
                        apuntar("banco_cobrar", {"id": int(p["movimiento"])})
                elif que == "acreedor":
                    h.poner_acreedor(str(p.get("iban") or ""), str(p.get("bic") or ""), str(p.get("sufijo") or "000"), p.get("visto"))
                elif que == "remesa":
                    hecho = h.remesar(str(p.get("cargo") or ""), quien=quien)
                    return self._responder(h.ver() | {"remesa": hecho})
                elif que == "anular":
                    h.anular(str(p["id"]), quien=quien)
                elif que == "abonar":
                    h.abonar(str(p["id"]), str(p.get("fecha") or ""), quien=quien)
                elif que in ("devolver", "no-devuelto"):
                    (h.devolver if que == "devolver" else h.no_devuelto)(str(p["numserie"]), quien=quien)
                else:
                    return self._responder({"error": "no existe"}, codigo=404)
            except a_la_vez.Otra as e:
                return self._responder({"error": str(e), "otra": True, **h.ver()}, codigo=409)
            except (NoSe, NoSePuede) as e:
                return self._responder({"error": str(e)}, codigo=409)
            except (KeyError, ValueError, a_la_vez.Cambiada):  # el movimiento o la factura ya no están, otra persona lo ha decidido, o lo que llega no es lo que manda la página
                return self._responder({"error": "Esto ha cambiado desde que abriste la página. No se ha guardado: recárgala y míralo otra vez."}, codigo=409)
            return self._responder(h.ver())

        def _anual(self, que, p):
            año = int(p["año"])
            if año not in AÑOS:
                raise ValueError(año)
            viejo = lambda version: self._responder({"error": "Esto se ha cambiado en otra ventana después de abrir esta página. Lo último que has escrito aquí no se ha guardado.",  # noqa: E731
                                                     "version": version}, codigo=409)
            guardada = None
            choca = lambda e: self._responder({"error": a_la_vez.de_la_hoja(e, bandeja.persona, self._nombre), "ahora": e.ahora}, codigo=409)  # noqa: E731
            if que == "bienes":
                if not isinstance(p["bienes"], list):
                    raise ValueError
                try:
                    guardada = guardar_bienes(bandeja, p["version"], p["bienes"])
                except Viejo:
                    return viejo(bandeja.bienes["version"])
            elif que == "terceros":
                perceptores = p.get("perceptores", {})
                if not all(isinstance(x, dict) for x in (p["provincias"], p["declarante"], p.get("locales", {}), perceptores)) \
                        or not all(isinstance(x, dict) for x in perceptores.values()):
                    raise ValueError
                try:
                    guardar_terceros(bandeja, p["version"], p["provincias"], p["declarante"], p.get("locales"), perceptores, año, p.get("visto"))
                except Viejo:
                    return viejo(bandeja.terceros["version"])
                except a_la_vez.Choca as e:
                    return choca(e)
            elif que == "renta":
                try:
                    guardar_renta(bandeja, año, p["version"], p["renta"], p.get("visto"))
                except Viejo:
                    return viejo(a_la_vez.corta(bandeja.hoja(año).get("renta") or {}))
                except a_la_vez.Choca as e:
                    return choca(e)
            elif que == "corregir":  # lo que ya se presentó y ahora sale distinto (`sustitutivas`)
                modelo, hacer = str(p["modelo"]), str(p["hacer"])
                if modelo not in sustitutivas.MODELOS or hacer not in ("fichero", "presentada", "igual", "deshacer"):
                    return self._responder({"error": "no existe"}, codigo=404)

                def copia():
                    copias.hacer(bandeja, f"antes de {'quitar' if hacer == 'deshacer' else 'apuntar'} el cambio del {modelo} de {año}")

                try:
                    if hacer == "fichero":
                        f, mal = sustitutivas.fichero(bandeja, año, modelo, str(p.get("justificante", "")))
                        return self._responder({"carpeta": str(f.parent), "fichero": f.name, "problemas": mal})
                    if hacer == "deshacer":
                        sustitutivas.deshacer(bandeja, año, modelo, copia)
                    else:
                        sustitutivas.presentada(bandeja, año, modelo, str(p.get("via", "")), str(p.get("justificante", "")), igual=hacer == "igual", copia=copia)
                except rectificar.NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=409)
                if apuntar:
                    apuntar("correccion_" + hacer, {"año": año, "modelo": modelo})
            elif que in ("fichero347", "fichero190", "fichero180", "fichero184"):
                f, mal = fichero_informativa(bandeja, año, que.removeprefix("fichero"))
                if mal:
                    return self._responder({"error": " ".join(mal)}, codigo=409)
                return self._responder({"carpeta": str(f.parent), "ficheros": [f.name]})
            elif que == "ficheros":
                a, f = ficheros_anual(bandeja, año)
                return self._responder({"carpeta": str(f.parent), "ficheros": [x.name for x in (f, a["libro_fondos"], a["fichero_390"]) if x],
                                        "problemas_aeat": a["problemas_aeat"], "preparado": preparado.ver_año(bandeja, año, a)})
            else:
                return self._responder({"error": "no existe"}, codigo=404)
            if que in ("bienes", "terceros", "renta"):
                self._escrito({"año": año, "que": que})
            self._responder(ver_anual(bandeja, año) | {"guardada": guardada})

        def _trimestre(self, que, p):
            año, t = int(p["año"]), int(p["t"])
            if que == "guardar":
                try:
                    guardar(bandeja, año, t, p.get("version"), p)
                except Viejo:
                    return self._responder({"error": "viejo"}, codigo=409)
                except a_la_vez.Choca as e:  # otra persona ha cambiado lo mismo: la pantalla enseña lo de las dos y se elige
                    return self._responder({"error": a_la_vez.de_la_hoja(e, bandeja.persona, self._nombre), "choca": e.partes, "otra": bool(e.quien) and e.quien != bandeja.persona,
                                            "ahora": ver(bandeja, año, t)}, codigo=409)
                self._escrito({"año": año, "t": t})
            elif que == "ficheros":
                hecho, hechos = ficheros(bandeja, año, t)
                return self._responder({"carpeta": str(bandeja.carpeta / "trimestres"), "ficheros": [f.name for f in hechos], "problemas_aeat": hecho["problemas_aeat"],
                                        "preparado": preparado.ver_trimestre(bandeja, año, t, hecho)})
            elif que in ("mes-presentado", "mes-deshacer"):  # el 303 de un mes (SII)
                per = str(p.get("periodo", ""))
                if not re.fullmatch(r"0[1-9]|1[0-2]|[1-4]T", per):
                    return self._responder({"error": "periodo"}, codigo=400)
                try:
                    if p.get("seguro") is not True and (pregunta := (antes_de_marcar if que == "mes-presentado" else antes_de_quitar)(bandeja, año, t, per)):
                        return self._responder({"pregunta": pregunta})
                    copias.hacer(bandeja, f"antes de {'marcar' if que == 'mes-presentado' else 'quitar la marca de'} presentado el 303 {per} de {año}")
                    (presentar_mes if que == "mes-presentado" else deshacer_mes)(bandeja, año, per)
                    if apuntar:
                        apuntar("presentado" if que == "mes-presentado" else "sin_presentar", {"año": año, "que": [f"303 {per}"]})
                except rectificar.NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=409)
                except ValueError:
                    return self._responder({"error": "Solo se quita la marca del último presentado."}, codigo=409)
            elif que in ("presentado", "deshacer"):
                try:
                    if p.get("seguro") is not True and (pregunta := (antes_de_marcar if que == "presentado" else antes_de_quitar)(bandeja, año, t)):
                        return self._responder({"pregunta": pregunta})
                    copias.hacer(bandeja, f"antes de {'marcar' if que == 'presentado' else 'quitar la marca de'} presentado el {t}T de {año}")
                    antes = set(bandeja.cierres.get(año, {}))
                    if que == "presentado":
                        presentar(bandeja, año, t, p.get("con_390") is True)
                    else:
                        deshacer_presentado(bandeja, año, t)
                    if apuntar:  # con uno se marcan también los de antes que faltaban
                        apuntar("presentado" if que == "presentado" else "sin_presentar", {"año": año, "que": [f"{q}T" for q in sorted(antes ^ set(bandeja.cierres.get(año, {})))]
                                                                                            + ["390"] * (que == "presentado" and p.get("con_390") is True)})
                except rectificar.NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=409)
            elif que == "corregir":  # lo que ya se presentó y ahora sale distinto (`rectificar`)
                cual, hacer, respuestas = str(p["que"]), str(p["hacer"]), {k: p.get(k) for k in ("justificante", "devuelta", "iban", "domiciliada")}
                if hacer not in ("fichero", "presentada", "igual", "deshacer"):
                    return self._responder({"error": "no existe"}, codigo=404)
                modelo = cual.partition(":")[0]

                def copia():
                    copias.hacer(bandeja, f"antes de {'quitar' if hacer == 'deshacer' else 'apuntar'} la corrección del {modelo} del {t}T de {año}")

                try:
                    if hacer == "fichero":
                        f, _ = rectificar.fichero(bandeja, año, t, cual, respuestas)
                        return self._responder({"fichero": f.name, "carpeta": str(f.parent)})
                    if hacer == "deshacer":
                        rectificar.deshacer(bandeja, año, t, cual, copia)
                    else:
                        rectificar.presentada(bandeja, año, t, cual, respuestas, igual=hacer == "igual", copia=copia)
                except rectificar.NoSePuede as e:
                    return self._responder({"error": str(e)}, codigo=409)
                if apuntar:
                    apuntar("correccion_" + hacer, {"año": año, "t": t, "modelo": modelo})
            else:
                return self._responder({"error": "no existe"}, codigo=404)
            self._responder(ver(bandeja, año, t))

    return fallos.Servidor(("127.0.0.1", puerto), Peticion)
