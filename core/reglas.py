"""Reglas de la app: inspecciones que cuentan en el mes, avance, semáforo, etiquetas y faltantes."""
from datetime import date, datetime

from sqlalchemy import DateTime, bindparam, text

from core import db


def limites_mes(hoy: date):
    """Primer día del mes y primer día del mes siguiente."""
    ini = hoy.replace(day=1)
    fin = date(ini.year + (ini.month == 12), ini.month % 12 + 1, 1)
    return ini.isoformat(), fin.isoformat()


# Inspecciones que cuentan en el mes para un inspector: las del mes, más las vencidas de meses anteriores que
# siguen pendientes o se realizaron este mes
SQL_MES = text("""
SELECT i.id, i.estado, i.fecha_limite, i.iniciada, o.numero AS ot, e.codigo,
  e.nombre AS equipo, p.nombre AS modelo
FROM inspecciones i
JOIN equipos e ON e.id = i.equipo_id
JOIN plantillas p ON p.id = e.plantilla_id
LEFT JOIN ots o ON o.id = i.ot_id
WHERE i.inspector_id = :insp
  AND i.fecha_limite < :fin
  AND (i.fecha_limite >= :ini OR i.estado = 'Pendiente' OR i.realizada >= :ini_dt)
ORDER BY CASE WHEN i.estado = 'Pendiente' THEN 0 ELSE 1 END, i.fecha_limite, i.id
""").bindparams(bindparam("ini_dt", type_=DateTime))


def inspecciones_mes(inspector_id: int, hoy: date):
    ini, fin = limites_mes(hoy)
    df = db.leer(SQL_MES, insp=inspector_id, ini=ini, fin=fin, ini_dt=datetime.fromisoformat(ini))
    df["borrador"] = df["iniciada"].notna()
    return df


def avance(realizadas: int, total: int) -> int:
    return int(realizadas * 100 / total + 0.5) if total else 0


def semaforo(pct: int, total: int, amarillo: int = 50, verde: int = 90) -> str:
    if not total:
        return "Sin asignaciones"
    return "Verde" if pct >= verde else "Amarillo" if pct >= amarillo else "Rojo"


def resumen(lista) -> dict:
    """Avance y semáforo de lo que devuelve inspecciones_mes. Lo usan las páginas 2 y 4, para que coincidan."""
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
