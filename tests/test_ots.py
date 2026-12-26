import io
from datetime import date

import pandas as pd
import pytest
from openpyxl import Workbook

from core import administrar as adm
from core import borrador, db, reglas
from tests.test_borrador import completar

pytestmark = pytest.mark.usefixtures("base")
UNO, DOS = "CONTRATISTA DEMO UNO", "CONTRATISTA DEMO DOS"
LUNES = "2030-01-07"
NUEVO = ("CSI", "GRU-01", "Unidad demo A", "Contratista Demo Uno", "Grúas", "Zona I", "Marca", "GR-1", "ACTIVO")
BAJA = ("CSI", "GRU-02", "Unidad demo A", "EMPRESA NUEVA", "Grúas", "Zona I", "Marca", "GR-1", "BAJA")


def programa(filas, maestro=(), hoja="S_02", cumplimiento=None):
    """Libro con la forma del programa real: títulos arriba, columnas de días, una segunda FECHA y listas al costado."""
    libro = Workbook()
    m = libro.active
    m.title = "DATOS"
    m.append(["CONTRATO", "EQUIPO", "UNIDAD", "EMPRESA RESPONSABLE", "FLOTA", "ZONA", "MARCA", "MODELO", "OPERATIVIDAD",
              None, "Equipo"])
    for f in maestro:
        m.append([*f, None, "OTRO-99"])
    m.append([None] * 9)
    m.append(["(Todas)", "OPERATIVIDAD", None, None, "Grúas", 3])  # tabla resumen debajo del maestro
    h = libro.create_sheet(hoja)
    h.append(["PROGRAMA DE INSPECCIONES"])
    h.append(["Semana 2"])
    h.append(["Datos del Equipo", None, None, None, None, None, None, date(2030, 1, 7)])
    h.append(["Unidad", "E.E. Encargada", "Ubicación", "Flota", "Equipo", "OT", "FECHA", "LUN", "CUMPLIMIENTO", "FECHA", "OVP"])
    for i, f in enumerate(filas):
        ot, equipo, fecha, *resto = f
        empresa = resto[0] if resto else "Contratista  demo UNO"
        h.append(["Unidad demo B", empresa, "ZONA III", "x", equipo, ot, fecha, "INS", (cumplimiento or {}).get(ot),
                  date(2031, 1, 1), "CAM-02"])
    s = io.BytesIO()
    libro.save(s)
    return s.getvalue()


def cargar(filas, maestro=(), crear=(), **otros):
    p = adm.leer_programa(programa(filas, maestro, **otros))
    return adm.cargar_semana(p["semanas"][0], p["maestro"], "a", crear)


def inspeccion(numero):
    df = db.leer("SELECT i.* FROM inspecciones i JOIN ots o ON o.id = i.ot_id WHERE o.numero = :n", n=numero)
    return None if df.empty else df.iloc[0]


def filas(todas=True):
    return adm.tabla_ots(todas=todas).to_dict("records")


def fila(numero):
    return next(f for f in filas() if f["ot"] == numero)


D1, D2 = date(2030, 1, 8), date(2030, 1, 10)


def test_cada_ot_del_programa_es_una_inspeccion_de_su_empresa():
    assert cargar([(4001, "CAM-01", D1), (4002, "cam-02", D2, "CONTRATISTA DEMO DOS")]) == (2, 0, [], [])
    i = inspeccion("4001")
    assert (i["empresa_id"], i["equipo_id"], i["fecha_limite"], i["creada_por"]) == (1, 1, "2030-01-08", "a")
    assert pd.isna(i["inspector_id"])
    f = fila("4002")
    assert (f["empresa"], f["equipo"], f["unidad"], f["ubicacion"]) == (DOS, "CAM-02", "Unidad demo B", "ZONA III")
    assert reglas.inspecciones_semana(2, D1).query("ot == '4002'")["ubicacion"].tolist() == ["ZONA III"]


def test_la_empresa_encargada_manda_sobre_la_del_equipo():
    cargar([(4001, "CAM-01", D1, DOS)])
    assert inspeccion("4001")["empresa_id"] == 2


def test_lee_la_semana_y_aparta_lo_que_no_se_carga():
    p = adm.leer_programa(programa([(4001, "CAM-01", D1), (4001, "CAM-01", D2), (None, "MON-01", D1), (4003, "CAM-01", D1),
                                    (4004, "CAM-01", D1)], cumplimiento={4003: "EJECUTADO", 4004: "NO EJECUTADO"}))
    s, = p["semanas"]
    assert (s["hoja"], s["inicio"], adm.nombre_semana(s["inicio"])) == ("S_02", LUNES, "Semana 2: 07/01 al 13/01/2030")
    assert (s["repetidas"], s["sin_numero"], s["ejecutadas"]) == (["4001"], ["MON-01"], ["4003"])
    adm.cargar_semana(s, [], "a")
    assert inspeccion("4001")["fecha_limite"] == "2030-01-10"  # la última
    assert inspeccion("4003") is None and inspeccion("4004") is not None


def test_una_ot_con_dos_equipos_es_un_error():
    with pytest.raises(adm.ConErrores, match="Una OT es de un solo equipo"):
        adm.leer_programa(programa([(4001, "CAM-01", D1), (4001, "MON-01", D1)]))


def test_reprogramar_mueve_la_misma_inspeccion_con_su_borrador():
    cargar([(4001, "CAM-01", D1)])
    i = int(inspeccion("4001")["id"])
    borrador.iniciar(i, 1)
    completar(i)
    assert cargar([(4001, "CAM-01", D1)]) == (0, 0, [], [])
    assert cargar([(4001, "CAM-01", date(2030, 1, 16))], hoja="S_03") == (0, 1, [], [])
    d = borrador.abrir(i, 1)
    assert inspeccion("4001")["id"] == i and d["fecha_limite"] == "2030-01-16" and d["tareas"][0]["resultado"] == "Conforme"


def test_una_realizada_no_cambia_al_reprogramar():
    cargar([(4001, "CAM-01", D1)])
    i = int(inspeccion("4001")["id"])
    borrador.iniciar(i, 1)
    completar(i)
    borrador.enviar(i, 5, None, None)
    assert cargar([(4001, "CAM-01", D2)]) == (0, 0, ["OT 4001 (ya fue realizada)"], [])
    assert fila("4001")["situacion"] == "Realizada por INSPECTOR DEMO SIN ASIGNACIONES"
    r = adm.realizadas().iloc[0]
    assert (r["ot"], r["inspector"], r["iniciada_por"], r["empresa"]) == (
        "4001", "INSPECTOR DEMO SIN ASIGNACIONES", "INSPECTOR DEMO UNO", UNO)


def test_avisa_las_que_ya_no_estan_en_la_hoja_sin_quitarlas():
    cargar([(4001, "CAM-01", D1), (4002, "MON-01", D1)])
    assert cargar([(4001, "CAM-01", D1)]) == (0, 0, [], ["4002"])
    assert inspeccion("4002") is not None


def test_agrega_desde_datos_solo_los_equipos_que_faltan():
    antes = len(adm.tabla("equipos"))
    p = adm.leer_programa(programa([(4001, "GRU-01", D1)], [NUEVO, BAJA]))
    assert [m["codigo"] for m in p["maestro"]] == ["GRU-01", "GRU-02"]
    falta = adm.por_agregar(p["semanas"][0]["filas"], p["maestro"])
    assert len(falta["equipos"]) == 1 and falta["empresas"] == [] and falta["equipos_sin_datos"] == []
    adm.cargar_semana(p["semanas"][0], p["maestro"], "a")
    t = adm.tabla("equipos").set_index("codigo")
    assert len(t) == antes + 1 and t.loc["GRU-01", ["nombre", "modelo", "empresa", "ubicacion"]].tolist() == [
        "Grúas", "GR-1", UNO, "Zona I"]
    assert adm.faltas_semana(LUNES) == (["GR-1"], [])


def test_equipo_o_empresa_desconocidos_no_guardan_nada():
    antes = filas(), len(adm.tabla("equipos"))
    p = adm.leer_programa(programa([(4001, "GRU-01", D1), (4002, "NO-1", D1), (4003, "CAM-01", D1, "Ajena")], [NUEVO]))
    falta = adm.por_agregar(p["semanas"][0]["filas"], p["maestro"])
    assert falta["equipos_sin_datos"] == ["NO-1"] and falta["empresas"] == ["Ajena"]
    with pytest.raises(adm.ConErrores) as e:
        adm.cargar_semana(p["semanas"][0], p["maestro"], "a")
    assert e.value.lista == ["Fila 6: no existe el equipo «NO-1».", "Fila 7: no existe la empresa «Ajena»."]
    assert (filas(), len(adm.tabla("equipos"))) == antes


def test_crear_la_empresa_nueva_y_avisar_que_no_tiene_trabajadores():
    assert cargar([(4001, "CAM-01", D1, "Ajena")], crear=["Ajena"])[0] == 1
    assert fila("4001")["empresa"] == "Ajena" and adm.faltas_semana(LUNES)[1] == ["Ajena"]


def test_maestro_completo_respeta_el_nombre_y_el_modelo_propio():
    from tests.test_administrar import xl
    p = adm.leer_programa(programa([], [NUEVO, BAJA]))["maestro"]
    with pytest.raises(adm.ConErrores, match="EMPRESA NUEVA"):
        adm.cargar_maestro(p)
    assert adm.cargar_maestro(p, ["EMPRESA NUEVA"]) == (2, 0)
    e = adm.tabla("equipos").set_index("codigo")
    assert e.loc["GRU-01", "activo"] and not e.loc["GRU-02", "activo"]
    ident = int(e.loc["GRU-01", "id"])
    adm.cargar_checklist(xl([{"descripcion": "Propia"}]), equipo_id=ident)
    db.ejecutar(db.equipos.update().where(db.equipos.c.id == ident).values(nombre="Mi grúa"))
    assert adm.cargar_maestro(p) == (0, 0)
    e = adm.tabla("equipos").set_index("codigo").loc["GRU-01"]
    assert (e["nombre"], e["modelo"]) == ("Mi grúa", "GR-1 · GRU-01")


def test_editar_en_la_tabla():
    cargar([(4001, "CAM-01", D1)])
    f = fila("4001")
    nueva = {"id": None, "ot": "4002", "equipo": "CAM-02", "empresa": None, "fecha_limite": pd.Timestamp(D2)}
    assert adm.guardar_ots([{**f, "equipo": "MON-01", "fecha_limite": date(2030, 2, 15)}, nueva], "a") == (1, 1, [])
    i = inspeccion("4001")
    assert i["fecha_limite"] == "2030-02-15" and inspeccion("4002")["empresa_id"] == 2  # la del equipo
    borrador.iniciar(int(i["id"]), 1)
    assert borrador.abrir(int(i["id"]), 1)["tareas"][0]["descripcion"] == "Tarea de prueba: horquillas"
    assert adm.guardar_ots(filas(), "a") == (0, 0, [])


def test_con_borrador_no_cambia_de_equipo_ni_de_empresa():
    borrador.iniciar(2, 1)
    f = fila("90000002")
    for cambio in ({"empresa": DOS}, {"equipo": "MON-01"}, {"activo": False}):
        assert adm.guardar_ots([{**f, **cambio}], "a") == (0, 0, ["OT 90000002 (ya tiene respuestas guardadas)"])


def test_desactivar_quita_la_pendiente_y_volver_a_cargar_no_la_revive():
    cargar([(4001, "CAM-01", D1)])
    adm.guardar_ots([{**fila("4001"), "activo": False}], "a")
    assert inspeccion("4001") is None and "4001" not in {f["ot"] for f in filas(todas=False)}
    assert cargar([(4001, "CAM-01", D1)])[2] == ["OT 4001 (está desactivada)"]
    adm.guardar_ots([{**fila("4001"), "activo": True}], "a")
    assert inspeccion("4001") is not None


@pytest.mark.parametrize("cambio, error", [
    ({"equipo": "NO"}, "no existe el equipo «NO»"), ({"fecha_limite": "pronto"}, "no se entiende la fecha"),
    ({"fecha_limite": None}, "falta la fecha"), ({"ot": ""}, "falta la OT"), ({"ot": "4009"}, "repite la OT"),
    ({"ot": "90000001"}, "ya está registrada con el equipo CAM-01")])
def test_un_error_no_guarda_nada(cambio, error):
    antes = filas()
    buena = {"ot": "4009", "equipo": "CAM-01", "fecha_limite": D1}
    with pytest.raises(adm.ConErrores) as e:
        adm.guardar_ots([buena, {**buena, "ot": "4010", **cambio}], "a")
    assert error in e.value.lista[0] and filas() == antes


def test_lo_descargado_se_puede_volver_a_cargar():
    p = adm.leer_programa(adm.excel_ots())
    assert adm.cargar_semana(p["semanas"][0], p["maestro"], "a")[:3] == (0, 0, [])


def test_archivos_que_no_son_un_programa():
    with pytest.raises(adm.ConErrores, match="No se pudo leer"):
        adm.leer_programa(b"x")
    assert adm.leer_programa(adm.excel_tabla("empresas")) == {"semanas": [], "maestro": []}


def test_las_creadas_sin_ot_se_ven_y_se_pueden_quitar():
    db.ejecutar(db.inspecciones.update().where(db.inspecciones.c.id.in_([2, 3])).values(ot_id=None))
    borrador.iniciar(2, 1)
    assert reglas.inspecciones_semana(1, db.hoy()).set_index("id")["ot"].isna()[2]
    assert set(adm.sin_ot()["id"]) == {2, 3}
    assert adm.quitar([1, 2, 3]) == 1 and adm.sin_ot()["id"].tolist() == [2]
