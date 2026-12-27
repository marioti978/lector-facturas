"""Los límites para seguir en módulos, en el régimen simplificado y en el de la agricultura: quien los pasa en un año queda fuera el siguiente
(art. 31 de la Ley del IRPF, 122 y 124 de la del IVA y 3 de la Orden de módulos)."""
import pytest
from facturas import cierre, limites, modulos, niveles
from facturas.apuntes import INGRESO, OTRO
from facturas.bandeja import Bandeja
from facturas.cuentas import preparar

BAR = {"personal no asalariado": 1, "personal asalariado": 1, "potencia electrica": 10, "mesas": 8, "longitud barra": 6}
EMPRESA, PERSONA, ALEMANA = "B00000018", "00000023T", "DE100000008"


def negocio(carpeta, año=2026, ventas=(), compras=(), enero=BAR, epigrafe="673.2", regimen="simplificado", tratos=(), **modulo):
    """Un negocio con módulos: `ventas` son (mes, base, NIF del cliente) y `compras`, (mes, base), de género y sin factura."""
    b = Bandeja(carpeta)
    escribe(b, año, ventas, compras, regimen, {"epigrafe": epigrafe, "poblacion": "30000", "un_local": "si", "enero": {k: str(v) for k, v in enero.items()},
                                               "media": {}, "asalariados_antes": "1"} | modulo)
    return b


def escribe(b, año, ventas=(), compras=(), regimen="", modulo=None):
    h = b.hoja(año)
    campo = regimen == "agricola"
    h["datos"] = h["datos"] | {"regimen_iva": regimen} | ({"actividad": "B01"} if campo else {"metodo_irpf": "modulos"} if modulo else {})
    if modulo:
        h["modulos"] = modulo
    h["ingresos"], h["otros"] = {}, {}
    b.guardar_hoja(año, h)
    for i, (mes, base, nif) in enumerate(ventas):
        apunta(b, año, "ingresos", mes, numero=f"V-{i}", nif=nif, nombre="Cliente" if nif else "", base=str(base), tipo="12" if campo else "10")
    for mes, base in compras:
        apunta(b, año, "otros", mes, concepto="G01", nombre="Género", importe=str(base))


def apunta(b, año, lista, mes, **k):
    """Una línea de «Ingresos» o de «Gastos sin factura», en su trimestre."""
    h = b.hoja(año)
    vacia = {c: "" for c in (INGRESO if lista == "ingresos" else OTRO)}
    h[lista].setdefault(str((mes + 2) // 3), []).append(vacia | {"fecha": f"{año}-{mes:02d}-10"} | k)
    b.guardar_hoja(año, h)


def dice(b, año, t, **k):
    """[(gravedad, texto)] de los avisos de los límites; cada uno, con su texto para los niveles llanos."""
    sale = [x for x in preparar(b, año, t)["avisos"] if any(q in x[1] for q in ("Quien lo pasa", "Con eso no se puede", "no puede estar en módulos en"))]
    assert all(niveles.aviso(x[1]) for x in sale)
    return sale


def test_los_topes_de_cada_año():
    """Los de ahora valen para quedarse en 2027; en 2028, si no se alargan otra vez, bajan (el del campo, solo el de las compras)."""
    assert limites.topes(2027) == {"ventas": 250000, "negocios": 125000, "compras": 250000}
    assert limites.topes(2028) == {"ventas": 150000, "negocios": 75000, "compras": 150000}
    assert limites.topes(2028, campo=True) == {"ventas": 250000, "negocios": None, "compras": 150000}


def test_quien_vende_mas_del_tope(tmp_path):
    b = negocio(tmp_path, ventas=[(2, 80000, ""), (5, 60000, ""), (8, 110000, ""), (11, 9000, "")])
    assert dice(b, 2026, 1) == [("ojo", "Módulos: a este paso, en 2026 serán unos 324.000 € de ventas (van 80.000,00 €), y el tope son 250.000 €. Quien lo pasa no puede "
                                        "seguir en módulos en 2027.")]
    assert "unos 282.000 € de ventas" in dice(b, 2026, 2)[0][1]  # 140.000 en 181 días
    (que, texto), = dice(b, 2026, 3)  # 250.000 justos no pasan, pero a este paso sí
    assert que == "ojo" and "(van 250.000,00 €)" in texto
    (que, texto), = dice(b, 2026, 4)
    assert que == "revisa" and texto.startswith("Módulos: en 2026 hay 259.000,00 € de ventas, y el tope son 250.000 €. Con eso no se puede seguir en módulos en 2027: ")
    assert "el IVA, en el régimen general" in texto
    punto, = [x for x in cierre.lista(b, 2026) if "seguir en módulos" in x["que"]]
    assert punto["estado"] == "falta" and "259.000,00 €" in punto["detalle"]


def test_lo_del_año_anterior_decide_si_se_puede_estar(tmp_path):
    b = negocio(tmp_path, ventas=[(3, 100, "")])
    assert not dice(b, 2026, 1)
    escribe(b, 2025, [(3, 251000, "")])  # en 2025, en estimación directa: los topes son los mismos
    (que, texto), = dice(b, 2026, 1)
    assert que == "antes" and texto.startswith("Módulos: en 2025 hubo 251.000,00 € de ventas, y el tope son 250.000 €. Con eso no se puede estar en módulos en 2026: ")
    assert "corrígelas en 2025" in texto


def test_lo_facturado_a_otros_negocios(tmp_path):
    """Cuentan las empresas (también las de fuera) y quien retiene; de una persona con su NIF no se sabe si compra para su negocio."""
    b = negocio(tmp_path, ventas=[(2, 60000, EMPRESA), (4, 50000, ALEMANA), (10, 14000, PERSONA), (11, 30000, "")])
    m = limites.medir(2026, 4, *[preparar(b, 2026, 4)[k] for k in ("datos", "ingresos", "gastos")])
    assert (m["ventas"], m["negocios"], m["quizas"]) == (154000, 110000, 14000)
    assert not dice(b, 2026, 4)
    escribe(b, 2026, [(2, 60000, EMPRESA), (4, 50000, ALEMANA), (10, 15001, PERSONA)], regimen="simplificado")
    (que, texto), = dice(b, 2026, 4)
    assert que == "ojo" and "110.000,00 € facturados a empresas y 15.001,00 € a personas con su NIF" in texto and "tope de 125.000 €" in texto
    h = b.hoja(2026)
    h["ingresos"]["4"][0]["retencion"] = "150,01"  # quien retiene es un negocio
    b.guardar_hoja(2026, h)
    (que, texto), = dice(b, 2026, 4)
    assert que == "revisa" and "125.001,00 € facturados a otros negocios, y el tope son 125.000 €" in texto


def test_las_compras_sin_los_sueldos_ni_los_bienes(tmp_path):
    b = negocio(tmp_path, compras=[(2, 200000), (10, 50000)])
    apunta(b, 2026, "otros", 6, concepto="G04", nombre="Nóminas", importe="40000")
    apunta(b, 2026, "otros", 6, concepto="G05", nombre="Seguridad Social", importe="9000")
    assert not dice(b, 2026, 4)
    apunta(b, 2026, "otros", 12, concepto="G12", nombre="Alquiler", importe="600")
    (que, texto), = dice(b, 2026, 4)
    assert que == "revisa" and "250.600,00 € de compras y gastos" in texto


def test_las_personas_de_la_actividad(tmp_path):
    """Un bar (673.2) admite 8 personas contando al titular: por horas, así que dos a media jornada son una."""
    assert modulos.actividad(2026, "673.2")["tope_personas"] == 8
    b = negocio(tmp_path / "justos", enero=BAR | {"personal asalariado": 7})
    assert not dice(b, 2026, 4)
    b = negocio(tmp_path / "pasa", enero=BAR | {"personal asalariado": 7.5})
    (que, texto), = dice(b, 2026, 4)
    assert que == "revisa" and "8,5 personas trabajando de media (el titular también cuenta), y el tope de esta actividad son 8" in texto
    # manda la media del año si se ha escrito, y el cónyuge cuenta por su tiempo entero, no por la mitad
    b = negocio(tmp_path / "media", enero=BAR | {"personal asalariado": 7.5}, media={"personal asalariado": "6"})
    assert not dice(b, 2026, 4)
    b = negocio(tmp_path / "conyuge", enero=BAR | {"personal no asalariado": 1.5, "personal asalariado": 6.5}, horas_titular="1800", horas_conyuge="1800")
    assert "8,5 personas" in dice(b, 2026, 4)[0][1]


def test_quien_empieza_a_mitad_de_año(tmp_path):
    """Lo del primer año se lleva al año entero (art. 3 de la Orden), y las personas del día en que empezó deciden si ese año puede estar."""
    b = negocio(tmp_path, ventas=[(8, 70000, ""), (11, 57000, "")], alta="2026-07-01")
    (que, texto), = dice(b, 2026, 4)
    assert que == "revisa" and "127.000,00 € de ventas en 184 días, que en un año entero serían 251.929 €, y el tope son 250.000 €" in texto
    b = negocio(tmp_path / "otro", alta="2026-07-01", enero=BAR | {"personal asalariado": 8})
    assert ("antes", "Módulos: la actividad empezó con 9 personas (el titular también cuenta), y el tope de esta actividad son 8: no puede estar en módulos en 2026 "
                     "(art. 3 de la Orden de módulos).") in dice(b, 2026, 3)


def test_los_vehiculos_de_un_transportista(tmp_path):
    a = modulos.actividad(2026, "722")
    assert a["tope_vehiculos"] == 4 and "tope_personas" not in a
    enero = {"personal no asalariado": 1, "personal asalariado": 4, "carga vehiculos": 40}
    ya = {}
    for n in (4, 5):
        b = negocio(tmp_path / str(n), epigrafe="722", enero=enero, vehiculos=str(n))
        ya[n] = [x for x in dice(b, 2026, 4) if "vehículos" in x[1]]
    assert not ya[4] and "5 vehículos, y el tope de esta actividad son 4" in ya[5][0][1]


@pytest.mark.parametrize("regimen,base", [("simplificado", 240000), ("recargo", 264000)])
def test_en_recargo_el_iva_que_se_cobra_es_ingreso(tmp_path, regimen, base):
    b = negocio(tmp_path, ventas=[(3, 240000, "")], regimen=regimen, epigrafe="647.1", enero={"personal no asalariado": 1})
    p = preparar(b, 2026, 4)
    assert limites.medir(2026, 4, p["datos"], p["ingresos"], p["gastos"])["ventas"] == base
    assert bool(dice(b, 2026, 4)) == (base > 250000)


def test_en_el_campo(tmp_path):
    """Sin la compensación, y sin mirar a quién se vende (casi todo, a cooperativas y mayoristas). Lo que va de año no dice cuánto será: se cobra al cosechar."""
    b = Bandeja(tmp_path)
    escribe(b, 2026, [(3, 200000, EMPRESA)], regimen="agricola")
    assert not dice(b, 2026, 1) and not dice(b, 2026, 4)
    escribe(b, 2026, [(3, 200000, EMPRESA), (9, 50100, EMPRESA)], regimen="agricola")
    (que, texto), = dice(b, 2026, 4)
    assert que == "revisa" and texto.startswith("Régimen de la agricultura: en 2026 hay 250.100,00 € de ventas, y el tope son 250.000 €. Con eso no se puede seguir en él en 2027")
    escribe(b, 2027, [(3, 100, "")], regimen="agricola")
    (que, texto), = dice(b, 2027, 1)
    assert que == "antes" and "Con eso no se puede estar en él en 2027" in texto


def test_en_2027_los_topes_bajan_si_no_se_alargan(tmp_path):
    b = negocio(tmp_path, año=2027, ventas=[(3, 151000, "")])
    (que, texto), = dice(b, 2027, 4)
    assert que == "revisa" and "el tope son 150.000 €" in texto and "en 2028 (salvo que se alarguen otra vez los límites, que valen hasta 2027): desde" in texto


def test_un_trimestre_sin_ingresos(tmp_path):
    """En módulos no hace falta apuntarlos para presentar, pero sin ellos no se sabe si se pasa de los topes; sin ningún dato-base, el 131 sale de ellos."""
    def avisa(b):
        return [x[0] for x in preparar(b, 2026, 1)["avisos"] if x[1].startswith("No hay ningún ingreso apuntado")]

    assert avisa(negocio(tmp_path / "m")) == ["ojo"]
    assert avisa(negocio(tmp_path / "a", alta="2026-04-15")) == []  # aún no había abierto
    assert avisa(negocio(tmp_path / "s", sin_datos_base="si")) == ["antes"]
    b = Bandeja(tmp_path / "d")
    escribe(b, 2026, regimen="")
    assert avisa(b) == ["antes"]
