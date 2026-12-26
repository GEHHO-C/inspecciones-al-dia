from datetime import datetime, timedelta

import pytest

from core import auth, db


@pytest.fixture
def reloj(base, monkeypatch):
    r = {"t": datetime(2026, 12, 20, 8, 0)}
    monkeypatch.setattr(db, "ahora", lambda: r["t"])
    return r


def test_dni_con_cero_inicial_ingresa(reloj):
    inspector_id, mensaje = auth.ingresar_dni("01234567")
    assert inspector_id and mensaje is None


@pytest.mark.parametrize("dni, mensaje", [
    ("1234567", auth.DNI_LARGO), ("", auth.DNI_LARGO), ("1234567a", auth.DNI_LARGO), ("١٢٣٤٥٦٧٨", auth.DNI_LARGO),
    ("99999999", auth.DNI_NO_REGISTRADO),   # no existe
    ("10000003", auth.DNI_NO_REGISTRADO),   # inspector inactivo
    ("10000004", auth.DNI_NO_REGISTRADO)])  # empresa inactiva
def test_dni_que_no_ingresa(reloj, dni, mensaje):
    assert auth.ingresar_dni(dni) == (None, mensaje)


def test_bloqueo_de_15_minutos_tras_5_fallos_del_mismo_dni(reloj):
    for _ in range(5):
        assert auth.ingresar_dni("99999999")[1] == auth.DNI_NO_REGISTRADO
        reloj["t"] += timedelta(minutes=2)
    assert auth.ingresar_dni("99999999")[1] == auth.DEMASIADOS
    assert auth.ingresar_dni("01234567")[0]  # otro DNI no se ve afectado
    reloj["t"] += timedelta(minutes=12, seconds=59)
    assert auth.ingresar_dni("99999999")[1] == auth.DEMASIADOS
    reloj["t"] += timedelta(seconds=1)
    assert auth.ingresar_dni("99999999")[1] == auth.DNI_NO_REGISTRADO


def test_limite_general_de_30_fallos(reloj):
    for n in range(30):
        assert auth.ingresar_dni(f"9000{n:04d}")[1] == auth.DNI_NO_REGISTRADO
    assert auth.ingresar_dni("01234567")[1] == auth.DEMASIADOS
    reloj["t"] += timedelta(minutes=15)
    assert auth.ingresar_dni("01234567")[0]


def test_cada_intento_queda_registrado(reloj):
    auth.ingresar_dni("99999999")
    auth.ingresar_dni("01234567")
    assert [bool(x) for x in db.leer("SELECT exito FROM ingresos ORDER BY id")["exito"]] == [False, True]


def test_codigo_de_empresa(reloj):
    db.ejecutar(db.parametros.update().where(db.parametros.c.clave == "pedir_codigo_empresa").values(valor="Sí"))
    assert auth.ingresar_dni("01234567", "DEMO2") == (None, auth.CODIGO_NO_COINCIDE)
    assert auth.ingresar_dni("01234567", "") == (None, auth.CODIGO_NO_COINCIDE)
    assert auth.ingresar_dni("01234567", " demo1 ")[0]


def test_administrador(reloj):
    assert auth.ingresar_admin(" Admin@Prueba.local ", "prueba123")[0]
    assert auth.ingresar_admin("otro@prueba.local", "prueba123") == (None, auth.CLAVE_INCORRECTA)
    for _ in range(5):
        assert auth.ingresar_admin("admin@prueba.local", "mala")[1] == auth.CLAVE_INCORRECTA
    assert auth.ingresar_admin("admin@prueba.local", "prueba123")[1] == auth.DEMASIADOS
    reloj["t"] += timedelta(minutes=15)
    assert auth.ingresar_admin("admin@prueba.local", "prueba123")[0]


def test_cambiar_clave(reloj, monkeypatch):
    def admin():
        return db.leer("SELECT * FROM administradores").iloc[0].to_dict()
    monkeypatch.setattr(db, "secreto", lambda s, c: "prueba123" if c == "clave_inicial" else None)
    assert auth.usa_clave_inicial(admin())
    assert auth.cambiar_clave(admin(), "mala", "nueva1234", "nueva1234")
    assert auth.cambiar_clave(admin(), "prueba123", "corta1", "corta1")
    assert auth.cambiar_clave(admin(), "prueba123", "nueva1234", "nueva1235")
    assert auth.cambiar_clave(admin(), "prueba123", "nueva1234", "nueva1234") is None
    assert not auth.usa_clave_inicial(admin()) and auth.ingresar_admin("admin@prueba.local", "nueva1234")[0]
