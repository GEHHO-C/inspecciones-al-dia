import os
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, text

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core import db  # noqa: E402


@pytest.fixture(params=["sqlite", "postgres"])
def url(request, tmp_path):
    """Una base vacía en cada motor. Postgres solo si PRUEBA_PG_URL apunta a una base DESECHABLE."""
    if request.param == "sqlite":
        return f"sqlite:///{tmp_path / 'prueba.db'}"
    pg = os.environ.get("PRUEBA_PG_URL")
    if not pg:
        pytest.skip("defina PRUEBA_PG_URL para probar en Postgres")
    eng = create_engine(pg)
    assert eng.url.host in ("localhost", "127.0.0.1"), "PRUEBA_PG_URL debe ser una base local: se borra todo"
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE"))
        c.execute(text("CREATE SCHEMA public"))
        for rol in ("anon", "authenticated"):  # como Supabase: estos roles reciben permisos en cada tabla nueva
            if not c.execute(text("SELECT 1 FROM pg_roles WHERE rolname = :r"), {"r": rol}).scalar():
                c.execute(text(f"CREATE ROLE {rol}"))
            c.execute(text(f"ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT ALL ON TABLES TO {rol}"))
    eng.dispose()
    return pg


@pytest.fixture
def eng(url, monkeypatch):
    monkeypatch.setattr(db, "secreto", lambda s, c: None)
    e = db.crear(url)
    if e.url.get_backend_name() == "postgresql":  # en Postgres no se cargan solos
        db.sembrar(e, prueba=True)
    yield e
    e.dispose()


@pytest.fixture
def base(eng, monkeypatch, tmp_path):
    """Base con datos de prueba conectada a la app, y las fotos en una carpeta temporal."""
    from core import almacen, auth
    monkeypatch.setattr(db, "engine", lambda: eng)
    monkeypatch.setattr(db, "es_local", lambda: True)
    monkeypatch.setattr(auth, "id_sesion", lambda: 1)  # la sesión del administrador de prueba
    monkeypatch.setattr(almacen, "LOCAL", tmp_path / "fotos")
    return tmp_path / "fotos"
