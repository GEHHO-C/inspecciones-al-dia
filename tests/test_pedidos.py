import io

import pytest
from openpyxl import load_workbook

from core import administrar as adm
from core import borrador, vista
from tests.test_borrador import COLEGA, DOS, UNO, completar

pytestmark = pytest.mark.usefixtures("base")


@pytest.fixture
def insp(base):
    borrador.iniciar(2, UNO)
    return 2


def test_varios_pedidos_de_companeros_en_la_misma_inspeccion(insp):
    borrador.agregar_pedido(insp, UNO, " 0012-A ", " Filtro de aceite ", 2)
    borrador.agregar_pedido(insp, COLEGA, "", "Aceite 15W40", 7.5)
    d = borrador.abrir(insp, UNO)
    assert [(p["codigo"], p["material"], p["cantidad"], p["quien"]) for p in d["pedidos"]] == [
        ("0012-A", "Filtro de aceite", 2, "INSPECTOR DEMO UNO"),
        (None, "Aceite 15W40", 7.5, "INSPECTOR DEMO SIN ASIGNACIONES")]
    borrador.quitar_pedido(insp, UNO, d["pedidos"][1]["id"])
    assert len(borrador.abrir(insp, UNO)["pedidos"]) == 1


@pytest.mark.parametrize("material, cantidad", [("", 1), ("  ", 1), (None, 1), ("X", None), ("X", 0), ("X", -1), ("X" * 151, 1)])
def test_exige_material_y_cantidad(insp, material, cantidad):
    with pytest.raises(borrador.Incompleta):
        borrador.agregar_pedido(insp, UNO, "1", material, cantidad)
    assert not borrador.abrir(insp, UNO)["pedidos"]


def test_son_opcionales_y_no_cambian_despues_de_enviar(insp):
    completar(insp)
    borrador.agregar_pedido(insp, UNO, "1", "X", 1)
    pedido = borrador.abrir(insp, UNO)["pedidos"][0]["id"]
    with pytest.raises(borrador.NoDisponible):
        borrador.agregar_pedido(insp, DOS, "1", "X", 1)
    assert borrador.enviar(insp, UNO, None, None)
    for accion in (lambda: borrador.agregar_pedido(insp, UNO, "1", "X", 1), lambda: borrador.quitar_pedido(insp, UNO, pedido)):
        with pytest.raises(borrador.NoDisponible):
            accion()


def test_descartar_borra_los_pedidos(insp):
    borrador.agregar_pedido(insp, UNO, "1", "X", 1)
    borrador.descartar(insp, UNO)
    assert not borrador.abrir(insp, UNO)["pedidos"] and adm.pedidos().empty


def test_el_administrador_los_ve_juntos_y_en_excel(insp):
    borrador.agregar_pedido(insp, UNO, "0012", "=Filtro", 2)
    f = adm.pedidos().iloc[0]
    assert f[["ot", "equipo", "empresa", "pedido_por", "inspeccion"]].tolist() == [
        "90000002", "CAM-01", "CONTRATISTA DEMO UNO", "INSPECTOR DEMO UNO", "En curso"]
    hoja = load_workbook(io.BytesIO(adm.excel_pedidos(adm.pedidos())))["Pedidos"]
    assert [c.value for c in hoja[2]][:5] == ["0012", "=Filtro", 2, "90000002", "CAM-01"] and hoja["B2"].data_type == "s"
    completar(insp)
    borrador.enviar(insp, UNO, None, None)
    assert adm.pedidos(insp)["inspeccion"].tolist() == ["Enviada"] and adm.pedidos(1).empty
    libro = load_workbook(io.BytesIO(adm.excel_resultados(adm.realizadas())))
    assert libro["Pedidos"]["C2"].value == "=Filtro"


def test_texto_literal_y_cantidad():
    assert vista.literal("a*b_1") == r"a\*b\_1" and (vista.cantidad(2.0), vista.cantidad(7.5)) == ("2", "7.5")
