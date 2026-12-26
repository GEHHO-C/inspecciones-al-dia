from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import insert

from core import db, reglas

HOY = date(2026, 12, 15)


@pytest.mark.parametrize("hoy, ini, fin", [
    (date(2026, 12, 21), date(2026, 12, 21), date(2026, 12, 28)), (date(2026, 12, 27), date(2026, 12, 21), date(2026, 12, 28)),
    (date(2027, 1, 1), date(2026, 12, 28), date(2027, 1, 4))])
def test_limites_semana_de_lunes_a_domingo(hoy, ini, fin):
    assert reglas.limites_semana(hoy) == (ini, fin)


@pytest.mark.parametrize("hechas, total, pct", [(7, 10, 70), (0, 0, 0), (0, 5, 0), (5, 5, 100), (1, 3, 33),
                                                (2, 3, 67), (1, 8, 13)])
def test_avance(hechas, total, pct):
    assert reglas.avance(hechas, total) == pct


@pytest.mark.parametrize("pct, color", [(0, "Rojo"), (49, "Rojo"), (50, "Amarillo"), (89, "Amarillo"),
                                        (90, "Verde"), (100, "Verde")])
def test_semaforo_cambia_en_50_y_90(pct, color):
    assert reglas.semaforo(pct, 100) == color


def test_semaforo_sin_asignaciones():
    assert reglas.semaforo(0, 0) == "Sin asignaciones"


@pytest.mark.parametrize("estado, limite, borrador, esperado", [
    ("Pendiente", "2026-12-15", False, "Pendiente"), ("Pendiente", "2026-12-14", False, "Vencida"),
    ("Pendiente", "2026-12-15", True, "En curso"), ("Pendiente", "2026-12-14", True, "Vencida"),
    ("Realizada", "2026-12-14", True, "Realizada")])
def test_etiqueta(estado, limite, borrador, esperado):
    assert reglas.etiqueta(estado, limite, borrador, HOY) == esperado


@pytest.mark.parametrize("respuestas, fotos, n_prueba, esperado", [
    ({1: "Conforme", 2: "Conforme"}, set(), 1, []),
    ({1: "Conforme", 2: "Disconforme"}, {2}, 1, []),
    ({1: "Conforme", 2: "Disconforme"}, set(), 1, ["Tareas disconformes sin foto: 1"]),
    ({1: "Conforme", 2: None}, set(), 1, ["Tareas por responder: 1"]),
    ({1: "Conforme", 2: "Conforme"}, set(), 0, ["Falta la foto de prueba de la inspección"]),
    ({}, set(), 0, ["Tareas por responder: 2", "Falta la foto de prueba de la inspección"])])
def test_faltantes(respuestas, fotos, n_prueba, esperado):
    assert reglas.faltantes([1, 2], respuestas, fotos, n_prueba) == esperado


@pytest.fixture
def semana(eng, monkeypatch):
    """Inspecciones con fechas fijas para la empresa 1, y una de otra empresa."""
    monkeypatch.setattr(db, "engine", lambda: eng)
    db.ejecutar(db.inspecciones.delete())

    def poner(limite, realizada=None, empresa=1, quien=1):
        db.ejecutar(insert(db.inspecciones).values(
            empresa_id=empresa, inspector_id=quien if realizada else None, equipo_id=1, fecha_limite=limite,
            realizada=realizada, estado="Realizada" if realizada else "Pendiente"))
    return poner


def test_que_inspecciones_cuentan_en_la_semana(semana):  # HOY es martes 15; la semana va del 14 al 20
    semana("2026-12-14", datetime(2026, 12, 14, 8))           # de la semana, realizada
    semana("2026-12-20", datetime(2026, 12, 15, 9), quien=5)  # la hizo un compañero: cuenta para todos
    semana("2026-12-20")                                      # domingo
    semana("2026-12-13")                                      # vencida, sigue pendiente
    semana("2026-12-12", datetime(2026, 12, 14, 0, 0))        # vencida, realizada al empezar esta semana
    semana("2026-12-11", datetime(2026, 12, 13, 23, 59))      # realizada la semana pasada: no cuenta
    semana("2026-12-21")                                      # semana siguiente: no cuenta
    semana("2026-12-16", empresa=2)                           # de otra empresa: no cuenta
    lista = reglas.inspecciones_semana(1, HOY)
    assert list(lista["fecha_limite"]) == ["2026-12-13", "2026-12-20", "2026-12-12", "2026-12-14", "2026-12-20"]
    assert lista["envio"].iloc[-1] == "INSPECTOR DEMO SIN ASIGNACIONES"
    assert reglas.resumen(lista) == {"realizadas": 3, "total": 5, "pct": 60, "semaforo": "Amarillo"}
    assert "2026-12-21" in set(reglas.inspecciones_semana(1, date(2026, 12, 21))["fecha_limite"])


def test_resumen_usa_los_cortes_de_parametros(semana):
    semana("2026-12-15", datetime(2026, 12, 14, 8))
    semana("2026-12-16")
    db.ejecutar(db.parametros.update().where(db.parametros.c.clave == "corte_amarillo").values(valor="60"))
    assert reglas.resumen(reglas.inspecciones_semana(1, HOY))["semaforo"] == "Rojo"


def test_resumen_sin_asignaciones(semana):
    assert reglas.resumen(reglas.inspecciones_semana(1, HOY)) == {
        "realizadas": 0, "total": 0, "pct": 0, "semaforo": "Sin asignaciones"}


def test_borrador_solo_en_la_iniciada(semana):
    semana("2026-12-15")
    semana("2026-12-16")
    db.ejecutar(db.inspecciones.update().where(db.inspecciones.c.fecha_limite == "2026-12-15").values(iniciada=db.ahora()))
    assert reglas.inspecciones_semana(1, HOY)["borrador"].tolist() == [True, False]


@pytest.mark.parametrize("estado, dias, color", [("Pendiente", -1, "rojo"), ("Pendiente", 0, "amarillo"), ("Pendiente", 1, "verde"),
                                                 ("Realizada", -1, "hecha"), ("Realizada", 0, "hecha")])
def test_color_de_la_etiqueta_segun_la_fecha(estado, dias, color):
    assert reglas.color_etiqueta(estado, (HOY + timedelta(days=dias)).isoformat(), HOY) == color
