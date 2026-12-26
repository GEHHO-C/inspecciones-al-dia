import pytest
from sqlalchemy import select, text, update

from core import accesos, administrar as adm
from core import auth, db

A = db.administradores


def fila(correo):
    with db.engine().connect() as c:
        return dict(c.execute(select(A).where(A.c.correo == correo)).mappings().one())


def entrar(monkeypatch, correo):
    monkeypatch.setattr(auth, "id_sesion", lambda: fila(correo)["id"])


def crear(correo="ana@x.com", rol=auth.CONSULTA, propia=True):
    clave = accesos.agregar("Ana", correo, rol)
    if propia:
        assert auth.cambiar_clave(fila(correo), clave, "propia1234", "propia1234") is None
    return clave


def test_agregar_da_una_clave_temporal_que_hay_que_cambiar(base):
    clave = crear(" Ana@X.com ".strip(), propia=False)
    f = fila("ana@x.com")
    assert clave not in f["clave_hash"] and auth.ingresar_admin("ANA@x.com", clave)[0] == f["id"]
    assert auth.usa_clave_inicial(f)
    assert auth.cambiar_clave(f, clave, "propia1234", "propia1234") is None
    assert not auth.usa_clave_inicial(fila("ana@x.com"))


@pytest.mark.parametrize("datos", [("", "a@x.com", "Consulta"), ("Ana", "sin arroba", "Consulta"), ("Ana", "a@x.com", "Jefe"),
                                   ("Ana", "Admin@prueba.local", "Consulta")])
def test_no_agrega_datos_malos_ni_correos_repetidos(base, datos):
    with pytest.raises(adm.ConErrores):
        accesos.agregar(*datos)
    assert len(accesos.lista()) == 1


INTENTOS = {
    "tabla": lambda: adm.guardar("empresas", [{"nombre": "Nueva", "activo": True}]),
    "ot": lambda: adm.guardar_ots([], "x"),
    "maestro": lambda: adm.cargar_maestro([], ["Nueva"]),
    "semana": lambda: adm.cargar_semana({"filas": [], "inicio": None, "ejecutadas": []}, [], "x", ["Nueva"]),
    "quitar": lambda: adm.quitar([1]),
    "parametros": lambda: adm.guardar_parametros(10, 20, 3, False),
    "agregar": lambda: accesos.agregar("B", "b@x.com", auth.ADMINISTRADOR),
    "subirse de tipo": lambda: accesos.cambiar(fila("ana@x.com")["id"], auth.ADMINISTRADOR, True),
    "clave ajena": lambda: accesos.renovar_clave(1),
}


@pytest.mark.parametrize("caso", INTENTOS)
@pytest.mark.parametrize("quien", ["consulta", "sin sesión", "de baja", "clave temporal"])
def test_solo_un_administrador_guarda(base, monkeypatch, caso, quien):
    crear(rol=auth.CONSULTA if quien == "consulta" else auth.ADMINISTRADOR, propia=quien != "clave temporal")
    if quien == "de baja":
        accesos.cambiar(fila("ana@x.com")["id"], auth.ADMINISTRADOR, False)
    if quien == "sin sesión":
        monkeypatch.setattr(auth, "id_sesion", lambda: None)
    else:
        entrar(monkeypatch, "ana@x.com")
    antes = db.leer("SELECT * FROM administradores ORDER BY id").to_json(), len(adm.tabla("empresas"))
    with pytest.raises(adm.ConErrores, match="no permite"):
        INTENTOS[caso]()
    assert antes == (db.leer("SELECT * FROM administradores ORDER BY id").to_json(), len(adm.tabla("empresas")))


def test_consulta_puede_ver_y_descargar(base, monkeypatch):
    crear()
    entrar(monkeypatch, "ana@x.com")
    assert adm.excel_resultados(adm.realizadas()) and adm.excel_pedidos(adm.pedidos()) and adm.excel_ots()


def test_siempre_queda_un_administrador_que_ya_puso_su_clave(base, monkeypatch):
    crear("temporal@x.com", auth.ADMINISTRADOR, propia=False)  # este todavía no ha ingresado
    for rol, activo in ((auth.CONSULTA, True), (auth.ADMINISTRADOR, False)):
        with pytest.raises(adm.ConErrores, match="al menos un administrador"):
            accesos.cambiar(1, rol, activo)
    assert fila("admin@prueba.local")["activo"] and fila("admin@prueba.local")["rol"] == auth.ADMINISTRADOR
    crear(rol=auth.ADMINISTRADOR)
    accesos.cambiar(1, auth.CONSULTA, True)
    entrar(monkeypatch, "ana@x.com")
    accesos.cambiar(1, auth.ADMINISTRADOR, False)
    assert auth.ingresar_admin("admin@prueba.local", "prueba123") == (None, auth.CLAVE_INCORRECTA)


def test_renovar_clave_quita_el_bloqueo(base):
    crear()
    for _ in range(5):
        auth.ingresar_admin("ana@x.com", "mala")
    assert auth.ingresar_admin("ana@x.com", "propia1234")[1] == auth.DEMASIADOS
    clave = accesos.renovar_clave(fila("ana@x.com")["id"])
    assert auth.ingresar_admin("ana@x.com", clave)[0] and auth.usa_clave_inicial(fila("ana@x.com"))
    with pytest.raises(adm.ConErrores):
        accesos.renovar_clave(1)  # la propia se cambia con Cambiar mi clave


def test_los_que_ya_existian_siguen_como_administradores(base, eng):
    with eng.begin() as c:
        c.execute(text("ALTER TABLE administradores DROP COLUMN rol"))
        c.execute(text("ALTER TABLE administradores DROP COLUMN clave_temporal"))
    db.migrar(eng)
    assert fila("admin@prueba.local")["rol"] == auth.ADMINISTRADOR
    assert auth.ingresar_admin("admin@prueba.local", "prueba123")[0] and not auth.usa_clave_inicial(fila("admin@prueba.local"))
    with eng.connect() as c:
        assert auth.puede_guardar(c)
    with eng.begin() as c:
        c.execute(update(A).values(rol="otro"))
    with eng.connect() as c:
        assert not auth.puede_guardar(c)
