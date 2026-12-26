"""Base de datos: Postgres (Supabase) en producción, SQLite en local.

La URL sale de st.secrets["database"]["url"] o de la variable DATABASE_URL.
Sin ninguna de las dos se usa data/inspecciones.db, con datos de prueba (en Streamlit Cloud el disco se borra).
"""
import hashlib
import os
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import (Boolean, CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, MetaData, String,
                        Table, Text, UniqueConstraint, create_engine, event, func, inspect, select, text)
from sqlalchemy.schema import CreateTable

TZ = ZoneInfo("America/Lima")
RAIZ = Path(__file__).resolve().parent.parent
md = MetaData()
VERSION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()


def _fk(nombre, destino, **kw):
    return Column(nombre, Integer, ForeignKey(f"{destino}.id"), index=True, **{"nullable": False, **kw})


def _activo():
    return Column("activo", Boolean, nullable=False, default=True)


empresas = Table(
    "empresas", md,
    Column("id", Integer, primary_key=True),
    Column("nombre", String(120), nullable=False, unique=True),
    Column("ruc", String(11)),
    Column("codigo", String(20)),  # solo se usa si pedir_codigo_empresa está en Sí
    _activo(),
)
inspectores = Table(
    "inspectores", md,
    Column("id", Integer, primary_key=True),
    Column("dni", String(8), nullable=False, unique=True),  # texto, para conservar los ceros iniciales
    Column("nombre", String(120), nullable=False),
    Column("puesto", String(80), nullable=False),
    _fk("empresa_id", "empresas"),
    _activo(),
    CheckConstraint("length(dni) = 8", name="ck_inspectores_dni"),
)
administradores = Table(
    "administradores", md,
    Column("id", Integer, primary_key=True),
    Column("nombre", String(120), nullable=False),
    Column("correo", String(120), nullable=False, unique=True),
    Column("clave_hash", String(200)),
    Column("rol", String(20)),  # Administrador o Consulta; cualquier otro valor solo permite consultar
    Column("clave_temporal", Boolean),  # la creó otro administrador: hay que cambiarla antes de entrar
    _activo(),
    Column("intentos", Integer, default=0),  # ingresos fallidos seguidos
    Column("bloqueado_hasta", DateTime),
)
plantillas = Table(
    "plantillas", md,
    Column("id", Integer, primary_key=True),
    Column("nombre", String(120), nullable=False, unique=True),
    Column("tipo_equipo", String(80)),
    _activo(),
)
tareas = Table(
    "tareas", md,
    Column("id", Integer, primary_key=True),
    _fk("plantilla_id", "plantillas"),
    Column("orden", Integer, nullable=False),
    Column("descripcion", Text, nullable=False),
    _activo(),
)
equipos = Table(
    "equipos", md,
    Column("id", Integer, primary_key=True),
    Column("codigo", String(40), nullable=False, unique=True),
    Column("nombre", String(120), nullable=False),
    Column("unidad", String(120)),
    Column("ubicacion", String(120)),
    _fk("empresa_id", "empresas"),
    _fk("plantilla_id", "plantillas"),
    _activo(),
)
ots = Table(
    "ots", md,  # órdenes de trabajo del programa semanal: un equipo cada una, a cargo de una empresa
    Column("id", Integer, primary_key=True),
    Column("numero", String(20), nullable=False, unique=True),
    _fk("equipo_id", "equipos"),
    _fk("empresa_id", "empresas"),  # la encargada según el programa, aunque el equipo figure con otra
    Column("fecha_limite", String(10), nullable=False),  # fecha programada, AAAA-MM-DD
    Column("unidad", String(120)),  # dónde está el equipo esa semana
    Column("ubicacion", String(120)),
    _activo(),
)
inspecciones = Table(
    "inspecciones", md,
    Column("id", Integer, primary_key=True),
    Column("ot_id", Integer, ForeignKey("ots.id")),  # vacío solo en las creadas antes de usar OT
    _fk("empresa_id", "empresas", nullable=True),  # sus trabajadores comparten la inspección; siempre se llena
    _fk("iniciada_por", "inspectores", nullable=True),
    _fk("inspector_id", "inspectores", nullable=True),  # quien la envió (antes de usar OT, a quien se asignó)
    _fk("equipo_id", "equipos"),
    Column("fecha_limite", String(10), nullable=False),  # AAAA-MM-DD
    Column("estado", String(10), nullable=False, default="Pendiente"),
    Column("iniciada", DateTime),
    Column("realizada", DateTime),
    Column("horometro", Float),
    Column("kilometraje", Float),
    Column("creada_por", String(120)),
    Index("uq_inspecciones_ot", "ot_id", unique=True),
    CheckConstraint("estado IN ('Pendiente', 'Realizada')", name="ck_inspecciones_estado"),
    CheckConstraint("horometro >= 0", name="ck_inspecciones_horometro"),
    CheckConstraint("kilometraje >= 0", name="ck_inspecciones_kilometraje"),
)
resultados = Table(
    "resultados", md,  # copia de las tareas al iniciar: cambiar la plantilla después no altera la inspección
    Column("id", Integer, primary_key=True),
    _fk("inspeccion_id", "inspecciones"),
    _fk("tarea_id", "tareas"),
    Column("orden", Integer, nullable=False),
    Column("descripcion", Text, nullable=False),
    Column("resultado", String(12)),  # vacío hasta que el inspector responde
    Column("comentario", Text),
    UniqueConstraint("inspeccion_id", "tarea_id", name="uq_resultados"),
    CheckConstraint("resultado IN ('Conforme', 'Disconforme')", name="ck_resultados_resultado"),
)
evidencias = Table(
    "evidencias", md,
    Column("id", Integer, primary_key=True),
    _fk("inspeccion_id", "inspecciones"),
    _fk("tarea_id", "tareas", nullable=True),  # vacío = foto de prueba de la inspección
    Column("ruta", String(200), nullable=False),
    Column("origen", String(10), nullable=False),
    Column("fecha_foto", DateTime, nullable=False),
    Column("subida", DateTime, nullable=False, default=lambda: ahora()),
    CheckConstraint("origen IN ('Cámara', 'Galería')", name="ck_evidencias_origen"),
)
pedidos = Table(
    "pedidos", md,  # materiales que se necesitan, anotados durante la inspección
    Column("id", Integer, primary_key=True),
    _fk("inspeccion_id", "inspecciones"),
    Column("codigo", String(40)),  # código SAP o número de parte; puede no conocerse
    Column("material", String(150), nullable=False),
    Column("cantidad", Float, nullable=False),
    _fk("pedido_por", "inspectores"),
    Column("creado", DateTime, nullable=False, default=lambda: ahora()),
    CheckConstraint("cantidad > 0", name="ck_pedidos_cantidad"),
)
envios_movil = Table(
    "envios_movil", md,  # lo que mandó cada celular; el id lo pone el celular, para no registrar dos veces lo mismo
    Column("id", String(36), primary_key=True),
    _fk("inspeccion_id", "inspecciones", nullable=True),
    _fk("inspector_id", "inspectores"),
    Column("recibido", DateTime, nullable=False),
    # Registrado; Repetido (otro la envió antes); No disponible (la OT cambió); Borrador (lo reemplazó un envío terminado)
    Column("estado", String(15), nullable=False),
    Column("contenido", Text),  # JSON con las respuestas de los que hay que revisar
    Column("revisado", Boolean, nullable=False, default=False),
)
sesiones_movil = Table(
    "sesiones_movil", md,
    Column("id", Integer, primary_key=True),
    Column("clave_hash", String(64), nullable=False, unique=True),
    _fk("inspector_id", "inspectores"),
    Column("creada", DateTime, nullable=False),
    Column("vence", DateTime, nullable=False),
)
ingresos = Table(
    "ingresos", md,  # intentos de ingreso de inspectores
    Column("id", Integer, primary_key=True),
    Column("fecha", DateTime, nullable=False, default=lambda: ahora(), index=True),
    Column("dni", String(8), nullable=False, index=True),
    Column("exito", Boolean, nullable=False),
)
parametros = Table(
    "parametros", md,
    Column("clave", String(40), primary_key=True),
    Column("valor", String(200), nullable=False),
    Column("descripcion", String(200)),
)

PARAMETROS = [
    ("corte_amarillo", "50", "Porcentaje desde el que el semáforo es amarillo"),
    ("corte_verde", "90", "Porcentaje desde el que el semáforo es verde"),
    ("max_fotos_prueba", "5", "Máximo de fotos de prueba por inspección"),
    ("pedir_codigo_empresa", "No", "Sí: la portada pide además el código de la empresa"),
]


def secreto(seccion, clave):
    """Lee st.secrets solo si existe un secrets.toml (evita el aviso 'No secrets found' en pantalla)."""
    if not any(p.exists() for p in (RAIZ / ".streamlit" / "secrets.toml", Path.home() / ".streamlit" / "secrets.toml")):
        return None
    try:
        return st.secrets[seccion][clave]
    except KeyError:
        return None


def _url():
    url = secreto("database", "url") or os.environ.get("DATABASE_URL")
    if not url:
        (RAIZ / "data").mkdir(exist_ok=True)
        return f"sqlite:///{RAIZ / 'data' / 'inspecciones.db'}"
    url = url.strip()
    for prefijo in ("postgres://", "postgresql://"):
        if url.startswith(prefijo):
            return url.replace(prefijo, "postgresql+psycopg2://", 1)
    return url


def es_local():
    return _url().startswith("sqlite")


def crear(url):
    """Abre la conexión y deja la base lista: tablas, protección y datos iniciales. Se puede repetir."""
    local = url.startswith("sqlite")
    eng = create_engine(url, pool_pre_ping=True, connect_args={} if local else {"connect_timeout": 15})
    if local:
        @event.listens_for(eng, "connect")
        def _claves_foraneas(con, _):  # SQLite no las comprueba si no se le pide
            con.execute("PRAGMA foreign_keys = ON")
    md.create_all(eng)
    migrar(eng)
    blindar(eng)
    sembrar(eng, prueba=local)
    return eng


@st.cache_resource(show_spinner="Conectando con la base de datos…", max_entries=1)
def _engine(url, version):
    return crear(url)


def engine():
    """Conexión única. Se renueva cuando cambia este archivo, para que una actualización de la app ponga al día las
    tablas aunque el servidor no se haya reiniciado."""
    return _engine(_url(), VERSION)


# Columnas agregadas después de la primera versión (create_all no modifica las tablas que ya existen)
NUEVAS = {"equipos": ["unidad", "ubicacion"], "inspecciones": ["ot_id", "empresa_id", "iniciada_por"],
          "administradores": ["rol", "clave_temporal"]}


def migrar(eng):
    """Pone al día una base creada con una versión anterior, sin perder datos."""
    local = eng.url.get_backend_name() == "sqlite"
    if local and not next(c for c in inspect(eng).get_columns("inspecciones") if c["name"] == "inspector_id")["nullable"]:
        _rehacer_inspecciones(eng)
    for tabla, columnas in NUEVAS.items():
        hay = {c["name"] for c in inspect(eng).get_columns(tabla)}
        with eng.begin() as c:
            for col in columnas:
                if col not in hay:
                    columna = md.tables[tabla].c[col]
                    tipo = columna.type.compile(eng.dialect)
                    ref = "".join(f" REFERENCES {f.column.table.name}(id)" for f in columna.foreign_keys)
                    c.execute(text(f"ALTER TABLE {tabla} ADD COLUMN {col} {tipo}{ref}"))
    with eng.begin() as c:
        c.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_inspecciones_ot ON inspecciones (ot_id)"))
        if not local:  # una OT no tiene trabajador, y dos pueden coincidir en equipo y fecha
            c.execute(text("ALTER TABLE inspecciones DROP CONSTRAINT IF EXISTS uq_inspecciones"))
            c.execute(text("ALTER TABLE inspecciones ALTER COLUMN inspector_id DROP NOT NULL"))
        # los que ya existían antes de haber tipos de acceso
        c.execute(text("UPDATE administradores SET rol = 'Administrador' WHERE rol IS NULL"))
        # las que se asignaron a un trabajador pasan a su empresa
        c.execute(text("UPDATE inspecciones SET empresa_id = (SELECT n.empresa_id FROM inspectores n "
                       "WHERE n.id = inspecciones.inspector_id) WHERE empresa_id IS NULL"))
        c.execute(text("UPDATE inspecciones SET iniciada_por = inspector_id "
                       "WHERE iniciada IS NOT NULL AND iniciada_por IS NULL"))


def _rehacer_inspecciones(eng):
    """SQLite no permite quitar un NOT NULL: se copia la tabla a una nueva con el mismo nombre."""
    viejas = ", ".join(c["name"] for c in inspect(eng).get_columns("inspecciones"))
    nueva = str(CreateTable(inspecciones).compile(eng)).replace("TABLE inspecciones", "TABLE inspecciones_nueva", 1)
    con = eng.raw_connection()
    try:
        con.executescript(f"""PRAGMA foreign_keys = OFF; BEGIN; {nueva};
            INSERT INTO inspecciones_nueva ({viejas}) SELECT {viejas} FROM inspecciones;
            DROP TABLE inspecciones; ALTER TABLE inspecciones_nueva RENAME TO inspecciones; COMMIT;
            PRAGMA foreign_keys = ON;""")
    finally:
        con.close()
    for indice in inspecciones.indexes:
        indice.create(eng)


def blindar(eng):
    """Supabase publica el esquema public en su API web. La app no la usa: activa RLS sin políticas y quita
    permisos a los roles anon y authenticated, así esa API no puede leer ni escribir."""
    if not eng.url.get_backend_name().startswith("postgresql"):
        return
    with eng.begin() as c:
        roles = c.execute(text("SELECT rolname FROM pg_roles WHERE rolname IN ('anon', 'authenticated')")).scalars().all()
        for t in md.sorted_tables:
            c.execute(text(f'ALTER TABLE public."{t.name}" ENABLE ROW LEVEL SECURITY'))
            for r in roles:
                c.execute(text(f'REVOKE ALL ON TABLE public."{t.name}" FROM {r}'))
        for r in roles:
            c.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM {r}"))
            c.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM {r}"))


def ahora():
    return datetime.now(TZ).replace(tzinfo=None)


def hoy():
    return ahora().date()


def leer(sql, **params):
    with engine().connect() as c:
        return pd.read_sql(text(sql) if isinstance(sql, str) else sql, c, params=params)


def ejecutar(stmt):
    with engine().begin() as c:
        return c.execute(stmt)


def parametros_todos():
    return dict(leer("SELECT clave, valor FROM parametros").itertuples(index=False, name=None))


def parametro(clave, defecto=""):
    df = leer("SELECT valor FROM parametros WHERE clave = :c", c=clave)
    return defecto if df.empty else str(df["valor"].iloc[0])


# ---------- carga inicial ----------
def _vacia(c, tabla):
    return c.execute(select(func.count()).select_from(tabla)).scalar() == 0


def sembrar(eng, prueba=False):
    """Parámetros y primer administrador. Con prueba=True (solo en local) agrega los datos ficticios de seed/."""
    with eng.begin() as c:
        hay = set(c.execute(select(parametros.c.clave)).scalars())
        faltan = [{"clave": k, "valor": v, "descripcion": d} for k, v, d in PARAMETROS if k not in hay]
        if faltan:
            c.execute(parametros.insert(), faltan)
        if _vacia(c, administradores):
            _sembrar_admin(c, prueba)
        if prueba and _vacia(c, empresas):
            _sembrar_prueba(c)


def _sembrar_admin(c, prueba):
    from core.auth import hash_pin
    correo, clave = secreto("admin", "correo"), secreto("admin", "clave_inicial")
    nombre = secreto("admin", "nombre") or "Administrador"
    if not (correo and clave):
        if not prueba:  # en internet nunca se crea un administrador con una clave conocida
            return
        correo, clave = "admin@prueba.local", "prueba123"
    c.execute(administradores.insert().values(nombre=nombre, correo=correo.strip().lower(),
                                              clave_hash=hash_pin(str(clave)), rol="Administrador", activo=True, intentos=0))


def _csv(nombre):
    df = pd.read_csv(RAIZ / "seed" / f"{nombre}.csv", dtype=str, keep_default_na=False)
    if "activo" in df:
        df["activo"] = df["activo"].str.strip().str.lower().isin(["sí", "si"])
    return df


def _ids(c, tabla, columna):
    return {valor: i for i, valor in c.execute(select(tabla.c.id, tabla.c[columna]))}


def _sembrar_prueba(c):
    c.execute(empresas.insert(), _csv("empresas").to_dict("records"))
    c.execute(plantillas.insert(), _csv("plantillas").to_dict("records"))
    emp, pla = _ids(c, empresas, "nombre"), _ids(c, plantillas, "nombre")

    df = _csv("tareas")
    df["plantilla_id"], df["orden"] = df.pop("plantilla").map(pla), df["orden"].astype(int)
    c.execute(tareas.insert(), df.to_dict("records"))

    df = _csv("inspectores")
    df["empresa_id"] = df.pop("empresa").map(emp)
    c.execute(inspectores.insert(), df.to_dict("records"))

    df = _csv("equipos")
    df["empresa_id"], df["plantilla_id"] = df.pop("empresa").map(emp), df.pop("plantilla").map(pla)
    c.execute(equipos.insert(), df.to_dict("records"))

    # Fechas límite según el día en que se crea la base, para tener siempre una vencida y una de la semana siguiente
    domingo = hoy() + timedelta(days=6 - hoy().weekday())
    limites = {"semana anterior": domingo - timedelta(days=7), "esta semana": domingo,
               "semana siguiente": domingo + timedelta(days=7)}
    df = _csv("inspecciones")
    df["equipo_id"] = df.pop("equipo").map(_ids(c, equipos, "codigo"))
    df["empresa_id"] = df["equipo_id"].map(dict(c.execute(select(equipos.c.id, equipos.c.empresa_id)).all()))
    df["fecha_limite"] = df["fecha_limite"].map(lambda v: limites[v].isoformat())
    c.execute(ots.insert(), df.assign(activo=True).to_dict("records"))
    df["ot_id"] = df.pop("numero").map(_ids(c, ots, "numero"))
    df["estado"], df["creada_por"] = "Pendiente", "datos de prueba"
    c.execute(inspecciones.insert(), df.to_dict("records"))
