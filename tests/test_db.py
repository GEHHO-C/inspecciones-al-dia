import pytest
from sqlalchemy import func, inspect, insert, select, text
from sqlalchemy.exc import IntegrityError

from core import db, reglas
from core.auth import hash_pin, verificar_pin

TABLAS = {"empresas", "inspectores", "administradores", "plantillas", "tareas", "equipos", "inspecciones",
          "resultados", "evidencias", "ingresos", "parametros", "ots", "pedidos",
          "envios_movil", "sesiones_movil"}


def contar(eng, tabla):
    with eng.connect() as c:
        return c.execute(select(func.count()).select_from(tabla)).scalar()


def test_crea_las_15_tablas(eng):
    assert set(inspect(eng).get_table_names()) == TABLAS


def test_parametros_iniciales(eng):
    with eng.connect() as c:
        assert dict(c.execute(select(db.parametros.c.clave, db.parametros.c.valor)).all()) == {
            "corte_amarillo": "50", "corte_verde": "90", "max_fotos_prueba": "5", "pedir_codigo_empresa": "No"}


def test_dni_conserva_el_cero_inicial(eng):
    with eng.connect() as c:
        assert "01234567" in c.execute(select(db.inspectores.c.dni)).scalars().all()


def test_sembrar_dos_veces_no_duplica_ni_pisa_cambios(eng):
    with eng.begin() as c:
        c.execute(db.parametros.update().where(db.parametros.c.clave == "corte_verde").values(valor="95"))
    antes = {t: contar(eng, db.md.tables[t]) for t in TABLAS}
    db.sembrar(eng, prueba=True)
    assert {t: contar(eng, db.md.tables[t]) for t in TABLAS} == antes
    with eng.connect() as c:
        assert c.execute(select(db.parametros.c.valor).where(db.parametros.c.clave == "corte_verde")).scalar() == "95"


def test_datos_de_prueba_cubren_tres_semanas(eng):
    ini, fin = (d.isoformat() for d in reglas.limites_semana(db.hoy()))
    with eng.connect() as c:
        fechas = c.execute(select(db.inspecciones.c.fecha_limite)).scalars().all()
    assert any(f < ini for f in fechas) and any(ini <= f < fin for f in fechas) and any(f >= fin for f in fechas)


def test_produccion_no_carga_datos_de_prueba_ni_clave_conocida(url, monkeypatch):
    monkeypatch.setattr(db, "secreto", lambda s, c: None)
    monkeypatch.setattr(db, "sembrar", lambda e, prueba: None)
    e = db.crear(url)
    monkeypatch.undo()
    monkeypatch.setattr(db, "secreto", lambda s, c: None)
    db.sembrar(e, prueba=False)
    assert contar(e, db.empresas) == 0 and contar(e, db.administradores) == 0
    datos = {"correo": " Jefe@Empresa.com", "nombre": "JEFE", "clave_inicial": "secreta-1"}
    monkeypatch.setattr(db, "secreto", lambda s, c: datos.get(c))
    db.sembrar(e, prueba=False)
    with e.connect() as c:
        fila = c.execute(select(db.administradores)).mappings().one()
    e.dispose()
    assert fila["correo"] == "jefe@empresa.com"
    assert "secreta-1" not in fila["clave_hash"] and verificar_pin("secreta-1", fila["clave_hash"])


INSP = dict(empresa_id=1, equipo_id=1, estado="Pendiente")
INVALIDOS = {
    "dni repetido": ("inspectores", dict(dni="01234567", nombre="X", puesto="X", empresa_id=1)),
    "dni corto": ("inspectores", dict(dni="1234567", nombre="X", puesto="X", empresa_id=1)),
    "empresa repetida": ("empresas", dict(nombre="CONTRATISTA DEMO UNO")),
    "equipo repetido": ("equipos", dict(codigo="CAM-01", nombre="X", empresa_id=1, plantilla_id=1)),
    "equipo sin nombre": ("equipos", dict(codigo="Z", empresa_id=1, plantilla_id=1)),
    "empresa inexistente": ("equipos", dict(codigo="Z", nombre="X", empresa_id=999, plantilla_id=1)),
    "estado no guardable": ("inspecciones", {**INSP, "fecha_limite": "2030-01-01", "estado": "Vencida"}),
    "horometro negativo": ("inspecciones", {**INSP, "fecha_limite": "2030-01-01", "horometro": -1}),
    "resultado desconocido": ("resultados", dict(inspeccion_id=1, tarea_id=1, orden=1, descripcion="X",
                                                 resultado="Quizá")),
    "pedido sin cantidad": ("pedidos", dict(inspeccion_id=1, material="X", cantidad=0, pedido_por=1)),
    "origen desconocido": ("evidencias", dict(inspeccion_id=1, ruta="x", origen="Web", fecha_foto=db.ahora())),
}


@pytest.mark.parametrize("caso", INVALIDOS)
def test_rechaza_datos_invalidos(eng, caso):
    tabla, fila = INVALIDOS[caso]
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(insert(db.md.tables[tabla]).values(**fila))


def test_un_numero_de_ot_no_se_repite(eng):
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(insert(db.ots).values(numero="90000001", equipo_id=3, empresa_id=1, fecha_limite="2030-01-01"))


def test_una_inspeccion_por_ot_y_un_resultado_por_tarea(eng):
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(insert(db.inspecciones).values(**INSP, fecha_limite="2030-01-01", ot_id=1))
    fila = dict(inspeccion_id=1, tarea_id=1, orden=1, descripcion="X")
    with eng.begin() as c:
        c.execute(insert(db.resultados).values(**fila))
    with pytest.raises(IntegrityError), eng.begin() as c:
        c.execute(insert(db.resultados).values(**fila))


def test_foto_de_prueba_sin_tarea(eng):
    with eng.begin() as c:
        c.execute(insert(db.evidencias).values(inspeccion_id=1, ruta="x.jpg", origen="Cámara", fecha_foto=db.ahora()))
        assert c.execute(select(db.evidencias.c.subida)).scalar() is not None


def test_rls_en_todas_las_tablas(eng):
    if eng.url.get_backend_name() != "postgresql":
        pytest.skip("RLS solo existe en Postgres")
    with eng.connect() as c:
        con_rls = set(c.execute(text("SELECT relname FROM pg_class WHERE relnamespace = 'public'::regnamespace "
                                     "AND relkind = 'r' AND relrowsecurity")).scalars())
        permisos = c.execute(text("SELECT count(*) FROM information_schema.role_table_grants "
                                  "WHERE table_schema = 'public' AND grantee IN ('anon', 'authenticated')")).scalar()
        politicas = c.execute(text("SELECT count(*) FROM pg_policies WHERE schemaname = 'public'")).scalar()
    assert con_rls == TABLAS and permisos == 0 and politicas == 0


def test_leer_ejecutar_y_parametro(eng, monkeypatch):
    monkeypatch.setattr(db, "engine", lambda: eng)
    db.ejecutar(insert(db.ingresos).values(dni="01234567", exito=True))
    assert len(db.leer("SELECT * FROM ingresos WHERE dni = :d", d="01234567")) == 1
    assert db.parametro("corte_verde") == "90" and db.parametro("no_existe", "x") == "x"


def test_huella_de_clave():
    h = hash_pin("clave")
    assert verificar_pin("clave", h) and not verificar_pin("otra", h) and not verificar_pin("clave", None)


def test_una_base_anterior_recibe_las_columnas_nuevas_sin_perder_datos(eng, url):
    with eng.begin() as c:
        for col in ("unidad", "ubicacion"):  # como estaba la base antes de tener estas columnas
            c.execute(text(f"ALTER TABLE equipos DROP COLUMN {col}"))
        antes = c.execute(text("SELECT id, codigo, nombre, empresa_id, plantilla_id FROM equipos ORDER BY id")).all()
        inspecciones = c.execute(text("SELECT COUNT(*) FROM inspecciones")).scalar()
    for _ in range(2):  # repetirlo no falla
        otra = db.crear(url)
        with otra.connect() as c:
            assert c.execute(text("SELECT id, codigo, nombre, empresa_id, plantilla_id FROM equipos ORDER BY id")).all() == antes
            assert c.execute(text("SELECT COUNT(*) FROM inspecciones")).scalar() == inspecciones
            assert c.execute(text("SELECT unidad, ubicacion FROM equipos")).all() == [(None, None)] * len(antes)
        otra.dispose()


INSPECCIONES_ANTES = """CREATE TABLE inspecciones_vieja (
  id {serie} PRIMARY KEY, inspector_id INTEGER NOT NULL REFERENCES inspectores(id),
  equipo_id INTEGER NOT NULL REFERENCES equipos(id), fecha_limite VARCHAR(10) NOT NULL, estado VARCHAR(10) NOT NULL,
  iniciada TIMESTAMP, realizada TIMESTAMP, horometro FLOAT, kilometraje FLOAT, creada_por VARCHAR(120),
  CONSTRAINT uq_inspecciones UNIQUE (inspector_id, equipo_id, fecha_limite))"""


def test_una_base_anterior_a_las_ot_conserva_todo_y_pasa_a_la_empresa(eng, url):
    pg = eng.url.get_backend_name() == "postgresql"
    con = eng.raw_connection()
    cur = con.cursor()
    pasos = [INSPECCIONES_ANTES.format(serie="SERIAL" if pg else "INTEGER"),
             "INSERT INTO inspecciones_vieja (inspector_id, equipo_id, fecha_limite, estado, iniciada, horometro) VALUES "
             "(1, 1, '2026-12-01', 'Pendiente', NULL, NULL), (2, 2, '2026-12-02', 'Pendiente', '2026-12-01 10:00:00', 5), "
             "(5, 1, '2026-12-03', 'Realizada', '2026-12-01 10:00:00', 7)",
             "DROP TABLE inspecciones" + (" CASCADE" if pg else ""), "DROP TABLE ots",
             "ALTER TABLE inspecciones_vieja RENAME TO inspecciones",
             "INSERT INTO resultados (inspeccion_id, tarea_id, orden, descripcion) VALUES (2, 1, 1, 'x')"]
    for p in (pasos if pg else ["PRAGMA foreign_keys = OFF", *pasos]):
        cur.execute(p)
    con.commit()
    con.close()
    eng.dispose()
    for _ in range(2):  # repetirlo no falla
        otra = db.crear(url)
        with otra.begin() as c:
            assert c.execute(text("SELECT id, inspector_id, empresa_id, iniciada_por, equipo_id, fecha_limite, estado, horometro "
                                  "FROM inspecciones WHERE ot_id IS NULL ORDER BY id")).all() == [
                (1, 1, 1, None, 1, "2026-12-01", "Pendiente", None), (2, 2, 2, 2, 2, "2026-12-02", "Pendiente", 5),
                (3, 5, 1, 5, 1, "2026-12-03", "Realizada", 7)]
            assert c.execute(text("SELECT COUNT(*) FROM resultados WHERE inspeccion_id = 2")).scalar() == 1
            if pg:
                assert c.execute(text("SELECT relrowsecurity FROM pg_class WHERE relname = 'ots'")).scalar()
        otra.dispose()
    with otra.begin() as c:  # ya admite varias sin trabajador para el mismo equipo y fecha
        for _ in range(2):
            c.execute(insert(db.inspecciones).values(**INSP, fecha_limite="2030-01-01"))
    with pytest.raises(IntegrityError), otra.begin() as c:
        c.execute(insert(db.inspecciones).values(**{**INSP, "equipo_id": 999}, fecha_limite="2030-01-01"))
    if not pg:
        with pytest.raises(IntegrityError), otra.begin() as c:  # las respuestas siguen ligadas a la tabla nueva
            c.execute(insert(db.resultados).values(inspeccion_id=999, tarea_id=1, orden=1, descripcion="x"))
    otra.dispose()
