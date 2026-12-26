"""Reglas de la app: inspecciones que cuentan en la semana, avance, semáforo, etiquetas y faltantes."""
from datetime import date, datetime, time, timedelta

from sqlalchemy import DateTime, bindparam, text

from core import db


def limites_semana(hoy: date):
    """Lunes de la semana y lunes de la siguiente."""
    ini = hoy - timedelta(days=hoy.weekday())
    return ini, ini + timedelta(days=7)


# Inspecciones que cuentan en la semana para una empresa: las programadas en ella, más las de semanas anteriores que
# siguen pendientes o se realizaron esta semana
SQL_SEMANA = text("""
SELECT i.id, i.estado, i.fecha_limite, i.iniciada, i.realizada, o.numero AS ot, e.codigo, e.nombre AS equipo,
  p.nombre AS modelo, COALESCE(o.ubicacion, e.ubicacion) AS ubicacion, a.nombre AS inicio, n.nombre AS envio
FROM inspecciones i
JOIN equipos e ON e.id = i.equipo_id
JOIN plantillas p ON p.id = e.plantilla_id
LEFT JOIN ots o ON o.id = i.ot_id
LEFT JOIN inspectores a ON a.id = i.iniciada_por
LEFT JOIN inspectores n ON n.id = i.inspector_id
WHERE i.empresa_id = :empresa
  AND i.fecha_limite < :fin
  AND (i.fecha_limite >= :ini OR i.estado = 'Pendiente' OR i.realizada >= :ini_dt)
ORDER BY CASE WHEN i.estado = 'Pendiente' THEN 0 ELSE 1 END, i.fecha_limite, i.id
""").bindparams(bindparam("ini_dt", type_=DateTime))


def inspecciones_semana(empresa_id: int, hoy: date):
    ini, fin = limites_semana(hoy)
    df = db.leer(SQL_SEMANA, empresa=empresa_id, ini=ini.isoformat(), fin=fin.isoformat(),
                 ini_dt=datetime.combine(ini, time()))
    df["borrador"] = df["iniciada"].notna()
    return df


def avance(realizadas: int, total: int) -> int:
    return int(realizadas * 100 / total + 0.5) if total else 0


def semaforo(pct: int, total: int, amarillo: int = 50, verde: int = 90) -> str:
    if not total:
        return "Sin asignaciones"
    return "Verde" if pct >= verde else "Amarillo" if pct >= amarillo else "Rojo"


def resumen(lista) -> dict:
    """Avance y semáforo de lo que devuelve inspecciones_semana. Lo usan las páginas 2 y 4, para que coincidan."""
    total, realizadas = len(lista), int((lista["estado"] == "Realizada").sum())
    pct = avance(realizadas, total)
    p = db.parametros_todos()
    color = semaforo(pct, total, int(p["corte_amarillo"]), int(p["corte_verde"]))
    return {"realizadas": realizadas, "total": total, "pct": pct, "semaforo": color}


def etiqueta(estado: str, fecha_limite: str, con_borrador: bool, hoy: date) -> str:
    """Etiqueta de la tarjeta. El día límite todavía no está vencida. Una vencida con borrador dice Vencida."""
    if estado == "Realizada":
        return "Realizada"
    if fecha_limite < hoy.isoformat():
        return "Vencida"
    return "En curso" if con_borrador else "Pendiente"


def color_etiqueta(estado: str, fecha_limite: str, hoy: date) -> str:
    """Sin realizar, según su fecha: rojo si ya pasó, amarillo si es hoy, verde si es después. Realizada, azul oscuro."""
    if estado == "Realizada":
        return "hecha"
    dia = hoy.isoformat()
    return "rojo" if fecha_limite < dia else "amarillo" if fecha_limite == dia else "verde"


def faltantes(tareas, respuestas, fotos_tarea, n_prueba) -> list[str]:
    """tareas: ids de tarea; respuestas: {tarea_id: resultado}; fotos_tarea: ids de tarea con foto."""
    f = []
    sin = [t for t in tareas if respuestas.get(t) not in ("Conforme", "Disconforme")]
    if sin:
        f.append(f"Tareas por responder: {len(sin)}")
    sin_foto = [t for t in tareas if respuestas.get(t) == "Disconforme" and t not in fotos_tarea]
    if sin_foto:
        f.append(f"Tareas disconformes sin foto: {len(sin_foto)}")
    if n_prueba < 1:
        f.append("Falta la foto de prueba de la inspección")
    return f
