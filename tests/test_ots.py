import io
from datetime import date

import pandas as pd
import pytest

from core import administrar as adm
from core import borrador, db, reglas
from tests.test_administrar import xl
from tests.test_borrador import completar

pytestmark = pytest.mark.usefixtures("base")
UNO = "INSPECTOR DEMO UNO · 01234567"


def ot(numero="4001", equipo="CAM-01", fecha_limite="2030-01-31", **otros):
    return {"ot": numero, "equipo": equipo, "fecha_limite": fecha_limite, **otros}


def inspeccion(numero, equipo="CAM-01"):
    df = db.leer("""SELECT i.* FROM inspecciones i JOIN ots o ON o.id = i.ot_id JOIN equipos e ON e.id = o.equipo_id
                    WHERE o.numero = :n AND e.codigo = :e""", n=numero, e=equipo)
    return None if df.empty else df.iloc[0]


def filas():
    return adm.tabla_ots(todas=True).to_dict("records")


def fila(numero):
    return next(f for f in filas() if f["ot"] == numero)


def test_ot_con_trabajador_crea_la_inspeccion_y_sin_trabajador_espera():
    assert adm.cargar_ots(xl([ot(dni="01234567"), ot("4002")]), "a") == (2, 0, [])
    i = inspeccion("4001")
    assert (i["inspector_id"], i["equipo_id"], i["fecha_limite"], i["creada_por"]) == (1, 1, "2030-01-31", "a")
    assert inspeccion("4002") is None and fila("4002")["situacion"] == "Sin trabajador"
    assert adm.repartir([fila("4002")["id"]], UNO, "a") == (0, 1, [])
    assert inspeccion("4002")["inspector_id"] == 1


def test_una_ot_con_varios_equipos_y_varias_ot_del_mismo_equipo_el_mismo_dia():
    n = adm.cargar_ots(xl([ot(dni="01234567"), ot(equipo="MON-01", dni="01234567"), ot("4002", dni="01234567")]), "a")
    assert n == (3, 0, [])
    ots = reglas.inspecciones_mes(1, date(2030, 1, 5))
    assert ots[ots["fecha_limite"] == "2030-01-31"][["ot", "codigo"]].values.tolist() == [
        ["4001", "CAM-01"], ["4001", "MON-01"], ["4002", "CAM-01"]]


def test_cambiar_el_equipo_de_la_ot_cambia_la_inspeccion_y_su_checklist():
    adm.cargar_ots(xl([ot(dni="01234567")]), "a")
    f = filas()
    next(x for x in f if x["ot"] == "4001").update(equipo="MON-01", fecha_limite=date(2030, 2, 15))
    assert adm.guardar_ots(f, "a") == (0, 1, [])
    i = inspeccion("4001", "MON-01")
    assert i["fecha_limite"] == "2030-02-15"
    borrador.iniciar(int(i["id"]), 1)
    d = borrador.abrir(int(i["id"]), 1)
    assert d["ot"] == "4001" and [t["descripcion"] for t in d["tareas"]][0] == "Tarea de prueba: horquillas"


def test_volver_a_cargar_la_semana_actualiza_sin_duplicar_ni_quitar_al_trabajador():
    adm.cargar_ots(xl([ot(dni="01234567")]), "a")
    assert adm.cargar_ots(xl([ot()]), "a") == (0, 0, [])
    assert adm.cargar_ots(xl([ot(fecha_limite="15/02/2030")]), "a") == (0, 1, [])
    assert inspeccion("4001")["fecha_limite"] == "2030-02-15" and inspeccion("4001")["inspector_id"] == 1


def test_con_borrador_solo_cambia_la_fecha():
    borrador.iniciar(2, 1)
    f = fila("90000002")
    assert adm.guardar_ots([{**f, "trabajador": "10000002"}], "a")[2] == ["OT 90000002 · CAM-01: tiene un borrador"]
    assert adm.guardar_ots([{**f, "activo": False}], "a")[1] == 0
    assert adm.guardar_ots([{**f, "fecha_limite": "2030-01-01"}], "a") == (0, 1, [])
    d = borrador.abrir(2, 1)
    assert d["fecha_limite"] == "2030-01-01" and len(d["tareas"]) == 3


def test_realizada_no_cambia_y_las_demas_filas_si():
    borrador.iniciar(2, 1)
    completar(2)
    borrador.enviar(2, 1, None, None)
    n = adm.guardar_ots([{**fila("90000002"), "fecha_limite": "2030-01-01"},
                         {**fila("90000003"), "fecha_limite": "2030-01-01"}], "a")
    assert n == (0, 1, ["OT 90000002 · CAM-01: ya fue realizada"])
    assert adm.realizadas().iloc[0]["ot"] == "90000002"
    assert "90000002" not in set(adm.tabla_ots()["ot"]) and "90000002" in set(adm.tabla_ots(todas=True)["ot"])


def test_desactivar_quita_la_pendiente_y_reactivar_la_devuelve():
    f = fila("90000003")
    adm.guardar_ots([{**f, "activo": False}], "a")
    assert inspeccion("90000003", "MON-01") is None and fila("90000003")["situacion"] == "Desactivada"
    adm.guardar_ots([{**f, "activo": True}], "a")
    assert inspeccion("90000003", "MON-01") is not None


@pytest.mark.parametrize("mala, error", [
    (ot(equipo="NO"), "no existe el equipo «NO»"), (ot(fecha_limite="pronto"), "no se entiende la fecha"),
    (ot(numero=""), "falta la OT"), (ot(dni="1234567"), "no existe el trabajador «1234567»"), (ot("4009"), "repite la OT")])
def test_un_error_no_guarda_nada(mala, error):
    antes = filas()
    with pytest.raises(adm.ConErrores) as e:
        adm.cargar_ots(xl([ot("4009"), mala]), "a")
    assert error in e.value.lista[0] and filas() == antes


def test_formatos_del_excel():
    f = pd.DataFrame([{"N OT": 4001, "Código equipo": "CAM-01", "Responsable": "INSPECTOR DEMO UNO", "Fecha": date(2030, 1, 31)},
                      {"N OT": 4002, "Código equipo": "CAM-01", "Responsable": None, "Fecha": None}])
    assert adm.cargar_ots(xl(f), "a", date(2030, 3, 1)) == (2, 0, [])
    assert inspeccion("4001")["fecha_limite"] == "2030-01-31" and fila("4002")["fecha_limite"] == "2030-03-01"


def test_lo_descargado_se_puede_volver_a_cargar():
    assert adm.cargar_ots(io.BytesIO(adm.excel_ots()), "a") == (0, 0, [])


def test_las_creadas_sin_ot_se_ven_y_se_pueden_quitar():
    db.ejecutar(db.inspecciones.update().where(db.inspecciones.c.id.in_([2, 3])).values(ot_id=None))
    borrador.iniciar(2, 1)
    assert reglas.inspecciones_mes(1, db.hoy()).set_index("id")["ot"].isna()[2]
    assert set(adm.sin_ot()["id"]) == {2, 3}
    assert adm.quitar([1, 2, 3]) == 1 and adm.sin_ot()["id"].tolist() == [2]
