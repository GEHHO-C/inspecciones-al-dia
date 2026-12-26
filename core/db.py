"""Base de datos: Postgres (Supabase) en producción, SQLite en local.

La URL sale de st.secrets["database"]["url"] o de la variable DATABASE_URL.
Sin ninguna de las dos se usa data/inspecciones.db, con datos de prueba (en Streamlit Cloud el disco se borra).
"""
import os
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pandas as pd
import streamlit as st
from sqlalchemy import (Boolean, CheckConstraint, Column, DateTime, Float, ForeignKey, Index, Integer, MetaData, String,
                        Table, Text, UniqueConstraint, create_engine, event, func, inspect, select, text)

TZ = ZoneInfo("America/Lima")
RAIZ = Path(__file__).resolve().parent.parent
md = MetaData()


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
    "ots", md,  # órdenes de trabajo de la semana; una OT con varios equipos ocupa una fila por equipo
    Column("id", Integer, primary_key=True),
    Column("numero", String(20), nullable=False),
    _fk("equipo_id", "equipos"),
    Column("fecha_limite", String(10), nullable=False),  # AAAA-MM-DD
    _fk("inspector_id", "inspectores", nullable=True),  # sin trabajador todavía no hay inspección
    Column("descripcion", String(200)),
    _activo(),
    UniqueConstraint("numero", "equipo_id", name="uq_ots"),
)
inspecciones = Table(
    "inspecciones", md,
    Column("id", Integer, primary_key=True),
    Column("ot_id", Integer, ForeignKey("ots.id")),  # vacío solo en las creadas antes de usar OT
    _fk("inspector_id", "inspectores"),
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


@st.cache_resource(show_spinner="Conectando con la base de datos…")
def _engine(url, estructura):
    return crear(url)


def engine():
    """Conexión única. Se renueva cuando cambian las columnas, para que una actualización de la app añada las nuevas
    aunque el servidor no se haya reiniciado."""
    return _engine(_url(), ",".join(str(c) for t in md.sorted_tables for c in t.columns))


# Columnas agregadas después de la primera versión (create_all no modifica las tablas que ya existen)
NUEVAS = {"equipos": ["unidad", "ubicacion"], "inspecciones": ["ot_id"]}


def migrar(eng):
    """Añade las columnas que falten, vacías, sin tocar los datos."""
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
        if eng.url.get_backend_name() == "postgresql":  # dos OT pueden coincidir en trabajador, equipo y fecha
            c.execute(text("ALTER TABLE inspecciones DROP CONSTRAINT IF EXISTS uq_inspecciones"))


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
                                              clave_hash=hash_pin(str(clave)), activo=True, intentos=0))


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

    # Fechas límite según el día en que se crea la base, para tener siempre una vencida y una del mes siguiente
    ini = hoy().replace(day=1)
    limites = {"mes anterior": ini - timedelta(days=1), "este mes": _fin_de_mes(ini),
               "mes siguiente": _fin_de_mes(_fin_de_mes(ini) + timedelta(days=1))}
    df = _csv("inspecciones")
    df["inspector_id"] = df.pop("dni").map(_ids(c, inspectores, "dni"))
    df["equipo_id"] = df.pop("equipo").map(_ids(c, equipos, "codigo"))
    df["fecha_limite"] = df["fecha_limite"].map(lambda v: limites[v].isoformat())
    c.execute(ots.insert(), df.assign(activo=True).to_dict("records"))
    df["ot_id"] = df.pop("numero").map(_ids(c, ots, "numero"))
    df["estado"], df["creada_por"] = "Pendiente", "datos de prueba"
    c.execute(inspecciones.insert(), df.to_dict("records"))


def _fin_de_mes(d: date) -> date:
    return (d.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
