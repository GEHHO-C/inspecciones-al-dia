from datetime import date, datetime

import pytest
from sqlalchemy import insert

from core import db, reglas

HOY = date(2026, 12, 15)


@pytest.mark.parametrize("hoy, ini, fin", [
    (date(2026, 12, 31), "2026-12-01", "2027-01-01"), (date(2026, 1, 1), "2026-01-01", "2026-02-01"),
    (date(2028, 2, 29), "2028-02-01", "2028-03-01")])
def test_limites_mes(hoy, ini, fin):
    assert reglas.limites_mes(hoy) == (ini, fin)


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
def mes(eng, monkeypatch):
    """Inspecciones con fechas fijas para el inspector 1, y una de otro inspector."""
    monkeypatch.setattr(db, "engine", lambda: eng)
    db.ejecutar(db.inspecciones.delete())

    def poner(limite, realizada=None, inspector=1, equipo=1):
        db.ejecutar(insert(db.inspecciones).values(
            inspector_id=inspector, equipo_id=equipo, fecha_limite=limite, realizada=realizada,
            estado="Realizada" if realizada else "Pendiente"))
    return poner


def test_que_inspecciones_cuentan_en_el_mes(mes):
    mes("2026-12-01", datetime(2026, 12, 1, 8))        # del mes, realizada
    mes("2026-12-31")                                  # último día del mes
    mes("2026-11-30")                                  # vencida, sigue pendiente
    mes("2026-11-29", datetime(2026, 12, 1, 0, 0))     # vencida, realizada al empezar este mes
    mes("2026-11-28", datetime(2026, 11, 30, 23, 59))  # realizada el mes pasado: no cuenta
    mes("2027-01-01")                                  # mes siguiente: no cuenta
    mes("2026-12-20", inspector=2)                     # de otro inspector: no cuenta
    lista = reglas.inspecciones_mes(1, HOY)
    assert list(lista["fecha_limite"]) == ["2026-11-30", "2026-12-31", "2026-11-29", "2026-12-01"]
    assert reglas.resumen(lista) == {"realizadas": 2, "total": 4, "pct": 50, "semaforo": "Amarillo"}
    assert "2027-01-01" in set(reglas.inspecciones_mes(1, date(2027, 1, 1))["fecha_limite"])


def test_resumen_usa_los_cortes_de_parametros(mes):
    mes("2026-12-10", datetime(2026, 12, 9, 8))
    mes("2026-12-11")
    db.ejecutar(db.parametros.update().where(db.parametros.c.clave == "corte_amarillo").values(valor="60"))
    assert reglas.resumen(reglas.inspecciones_mes(1, HOY))["semaforo"] == "Rojo"


def test_resumen_sin_asignaciones(mes):
    assert reglas.resumen(reglas.inspecciones_mes(1, HOY)) == {
        "realizadas": 0, "total": 0, "pct": 0, "semaforo": "Sin asignaciones"}


def test_borrador_solo_en_la_iniciada(mes):
    mes("2026-12-10")
    mes("2026-12-11")
    db.ejecutar(db.inspecciones.update().where(db.inspecciones.c.fecha_limite == "2026-12-10").values(iniciada=db.ahora()))
    assert reglas.inspecciones_mes(1, HOY)["borrador"].tolist() == [True, False]
