import io
from datetime import date

import pandas as pd
import pytest
from openpyxl import load_workbook

from core import administrar as adm
from core import borrador, db

pytestmark = pytest.mark.usefixtures("base")


def xl(filas):
    s = io.BytesIO()
    pd.DataFrame(filas).to_excel(s, index=False)
    s.seek(0)
    return s


def filas(nombre):
    return adm.tabla(nombre).to_dict("records")


def test_editar_agregar_y_desactivar():
    f = filas("inspectores")
    f[0]["activo"], f[0]["puesto"] = False, "Supervisor"
    f.append({"id": None, "dni": "00000009", "nombre": "NUEVO", "puesto": "X", "empresa": "CONTRATISTA DEMO DOS"})
    assert adm.guardar("inspectores", f) == (1, 1)
    t = adm.tabla("inspectores").set_index("dni")
    assert not t.loc["01234567", "activo"] and t.loc["01234567", "puesto"] == "Supervisor" and t.loc["00000009", "activo"]
    assert adm.guardar("inspectores", filas("inspectores")) == (0, 0)


@pytest.mark.parametrize("nombre, fila, error", [
    ("inspectores", dict(dni="1234567", nombre="X", puesto="X", empresa="CONTRATISTA DEMO UNO"), "8 dígitos"),
    ("inspectores", dict(dni="01234567", nombre="X", puesto="X", empresa="CONTRATISTA DEMO UNO"), "repite dni"),
    ("inspectores", dict(dni="11111111", nombre="X", puesto="", empresa="CONTRATISTA DEMO UNO"), "falta puesto"),
    ("equipos", dict(codigo="Z", nombre="X", empresa="NO EXISTE", modelo="PRUEBA - Camioneta"), "no existe la empresa"),
    ("tareas", dict(modelo="PRUEBA - Camioneta", orden="uno", descripcion="X"), "número entero"),
    ("empresas", dict(nombre="Y", ruc="123"), "RUC")])
def test_errores_no_guardan_nada(nombre, fila, error):
    antes = filas(nombre)
    f = [dict(x) for x in antes]
    f[0]["activo"] = False if nombre == "tareas" else f[0]["activo"]
    with pytest.raises(adm.ConErrores) as e:
        adm.guardar(nombre, f + [fila])
    assert error in e.value.lista[0]
    assert filas(nombre) == antes


def test_excel_de_inspectores_agrega_y_actualiza():
    n = adm.cargar_excel("inspectores", xl([
        {"DNI": "01234567", "Nombre": "CAMBIADO", "Puesto": "P", "Empresa": "CONTRATISTA DEMO DOS", "Activo": "Sí"},
        {"DNI": "00012345", "Nombre": "NUEVO", "Puesto": "P", "Empresa": "CONTRATISTA DEMO UNO", "Activo": "No"}]))
    t = adm.tabla("inspectores").set_index("dni")
    assert n == (1, 1) and t.loc["01234567", "empresa"] == "CONTRATISTA DEMO DOS" and not t.loc["00012345", "activo"]
    assert len(t) == 6


def test_excel_con_ids_y_con_dni_numerico():
    assert adm.cargar_excel("equipos", xl([dict(codigo="N-1", nombre="X", empresa_id=1, plantilla_id=1)])) == (1, 0)
    with pytest.raises(adm.ConErrores) as e:  # Excel quitó el cero
        adm.cargar_excel("inspectores", xl([dict(dni=1234567, nombre="X", puesto="X", empresa_id=1)]))
    assert "formato Texto" in e.value.lista[0]


def test_excel_invalido():
    for archivo, error in ((io.BytesIO(b"x"), "No se pudo leer"), (xl([{"dni": "1"}]), "Faltan columnas")):
        with pytest.raises(adm.ConErrores) as e:
            adm.cargar_excel("inspectores", archivo)
        assert error in e.value.lista[0]


@pytest.mark.parametrize("nombre", list(adm.TABLAS))
def test_lo_descargado_se_puede_volver_a_cargar(nombre):
    assert adm.cargar_excel(nombre, io.BytesIO(adm.excel_tabla(nombre))) == (0, 0)


def activas(plantilla):
    t = adm.tabla("tareas")
    return t[(t["modelo"] == plantilla) & t["activo"].astype(bool)].sort_values("orden")["descripcion"].tolist()


def test_checklist_por_tipo_crea_modelos_y_reemplaza():
    borrador.iniciar(2, 1)
    antes = borrador.abrir(2, 1)["tareas"]
    hechas, n = adm.cargar_checklist(xl([
        {"modelo": "PRUEBA - Camioneta", "orden": 1, "descripcion": "Luces"},
        {"modelo": "Grúa", "orden": None, "descripcion": "Gancho"},
        {"modelo": "Grúa", "orden": None, "descripcion": "Cable"}]))
    assert n == 3 and set(hechas) == {"PRUEBA - Camioneta", "Grúa"}
    assert activas("PRUEBA - Camioneta") == ["Luces"] and activas("Grúa") == ["Gancho", "Cable"]
    assert len(activas("PRUEBA - Montacargas")) == 2
    assert borrador.abrir(2, 1)["tareas"] == antes  # la ya iniciada no cambia


def test_checklist_para_un_equipo():
    archivo = [{"Descripción": "Propia 1"}, {"Descripción": "Propia 2"}]
    assert adm.cargar_checklist(xl(archivo), equipo_id=1) == (["PRUEBA - Camioneta · CAM-01"], 2)
    e = adm.tabla("equipos").set_index("codigo")["modelo"]
    assert e["CAM-01"] == "PRUEBA - Camioneta · CAM-01" and e["CAM-02"] == "PRUEBA - Camioneta"
    adm.cargar_checklist(xl(archivo[:1]), equipo_id=1)
    assert activas("PRUEBA - Camioneta · CAM-01") == ["Propia 1"] and len(activas("PRUEBA - Camioneta")) == 3


def test_checklist_con_error_no_cambia_nada():
    antes = filas("tareas"), filas("plantillas")
    with pytest.raises(adm.ConErrores):
        adm.cargar_checklist(xl([{"modelo": "Nueva", "orden": 1, "descripcion": "A"},
                                 {"modelo": "Nueva", "orden": 1, "descripcion": "B"}]))
    assert (filas("tareas"), filas("plantillas")) == antes


def test_modelos_de_checklist_se_pueden_cargar():
    assert adm.cargar_checklist(io.BytesIO(adm.modelo_checklist()))[1] == 2
    assert adm.cargar_checklist(io.BytesIO(adm.modelo_checklist(True)), equipo_id=1)[1] == 2


def test_asignar_varias_y_quitar_solo_sin_borrador():
    f = date(2030, 1, 31)
    assert adm.asignar(1, [1, 3], f, "a") == (2, set())
    assert adm.asignar(1, [1, 2], f, "a") == (1, {1})
    ids = adm.asignaciones().query("fecha_limite == '2030-01-31'")["id"].tolist()
    borrador.iniciar(ids[0], 1)
    assert adm.quitar(ids) == 2
    assert adm.asignaciones().query("fecha_limite == '2030-01-31'")["id"].tolist() == [ids[0]]


def test_resultados_y_excel():
    from tests.test_borrador import foto
    borrador.iniciar(2, 1)
    ts = [t["tarea_id"] for t in borrador.abrir(2, 1)["tareas"]]
    for t in ts:
        borrador.responder(2, 1, t, "Conforme")
    borrador.responder(2, 1, ts[0], "Disconforme")
    foto(2, ts[0])
    foto(2)
    borrador.enviar(2, 1, 10, None, {ts[0]: "=1+1"})
    df = adm.realizadas()
    assert df.iloc[0][["codigo", "resultado", "disconformes", "tareas"]].tolist() == ["CAM-01", "Disconforme", 1, 3]
    tareas, evidencias = adm.detalle(2)
    assert len(tareas) == 3 and len(evidencias) == 2
    libro = load_workbook(io.BytesIO(adm.excel_resultados(df)))
    celda = next(c for fila in libro["Tareas"].iter_rows() for c in fila if c.value == "=1+1")
    assert celda.data_type == "s" and libro["Inspecciones"]["F2"].value == "01234567"


def test_parametros():
    adm.guardar_parametros(60, 80, 3, True)
    assert db.parametros_todos() == {"corte_amarillo": "60", "corte_verde": "80", "max_fotos_prueba": "3",
                                     "pedir_codigo_empresa": "Sí"}
    with pytest.raises(adm.ConErrores):
        adm.guardar_parametros(90, 50, 3, True)


def test_equipos_con_unidad_y_ubicacion():
    fila = dict(codigo="N-1", nombre="X", empresa="CONTRATISTA DEMO UNO", plantilla="PRUEBA - Camioneta")
    assert adm.cargar_excel("equipos", xl([{**fila, "Unidad": "Mina", "Ubicación": "Nivel 2"}])) == (1, 0)
    f = adm.tabla("equipos").set_index("codigo").loc["N-1"]
    assert (f["unidad"], f["ubicacion"]) == ("Mina", "Nivel 2")
    assert adm.cargar_excel("equipos", xl([{**fila, "unidad": ""}])) == (0, 1)  # celda vacía: se borra
    f = adm.tabla("equipos").set_index("codigo").loc["N-1"]
    assert pd.isna(f["unidad"]) and f["ubicacion"] == "Nivel 2"  # columna ausente: se conserva


def test_excel_sin_columnas_opcionales_conserva_lo_que_habia():
    db.ejecutar(db.equipos.update().where(db.equipos.c.codigo == "CAM-01").values(activo=False))
    antes = filas("equipos")
    assert adm.cargar_excel("equipos", xl([dict(codigo="CAM-01", nombre="Camioneta demo 1",
                                                empresa="CONTRATISTA DEMO UNO", plantilla="PRUEBA - Camioneta")])) == (0, 0)
    assert filas("equipos") == antes


def test_checklist_con_la_columna_plantilla_de_los_primeros_archivos():
    assert adm.cargar_checklist(xl([{"plantilla": "Grúa", "orden": 1, "descripcion": "Gancho"}])) == (["Grúa"], 1)


def test_lo_que_ve_el_administrador_dice_modelo():
    for nombre in ("equipos", "tareas"):
        assert "modelo" in adm.tabla(nombre) and "plantilla" not in adm.tabla(nombre)
    with pytest.raises(adm.ConErrores) as e:
        adm.cargar_excel("equipos", xl([dict(codigo="Z", nombre="X", empresa="CONTRATISTA DEMO UNO", modelo="Nuevo")]))
    assert "no existe el modelo «Nuevo»" in e.value.lista[0]
