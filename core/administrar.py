"""Lógica de Administración: guardar tablas editadas, cargar desde Excel, programa semanal de OT y exportar resultados."""
import io
import json
import re
import unicodedata
from contextlib import contextmanager
from datetime import date, datetime, timedelta

import pandas as pd
from openpyxl import load_workbook
from sqlalchemy import and_, delete, exists, insert, select, update
from sqlalchemy.exc import IntegrityError

from core import auth, db, vista

I, R, E = db.inspecciones, db.resultados, db.evidencias

# Por tabla: columnas que se editan, las obligatorias, la que identifica cada fila y las que apuntan a otra tabla.
# En pantalla y en Excel se usa el nombre de la empresa o del modelo en lugar de su id. El «modelo» del equipo es la
# tabla plantillas: cada modelo tiene su checklist.
COL_ID = {"empresa": "empresa_id", "modelo": "plantilla_id"}
TABLAS = {
    "empresas": dict(cols=["nombre", "ruc", "codigo"], oblig=["nombre"], clave=["nombre"], ref={}),
    "inspectores": dict(cols=["dni", "nombre", "puesto", "empresa"], oblig=["dni", "nombre", "puesto", "empresa"],
                        clave=["dni"], ref={"empresa": "empresas"}),
    "equipos": dict(cols=["codigo", "nombre", "unidad", "ubicacion", "empresa", "modelo"],
                    oblig=["codigo", "nombre", "empresa", "modelo"], clave=["codigo"],
                    ref={"empresa": "empresas", "modelo": "plantillas"}),
    "plantillas": dict(cols=["nombre", "tipo_equipo"], oblig=["nombre"], clave=["nombre"], ref={}),
    "tareas": dict(cols=["modelo", "orden", "descripcion"], oblig=["modelo", "orden", "descripcion"],
                   clave=["modelo", "orden"], ref={"modelo": "plantillas"}),
}


class ConErrores(Exception):
    """No se guardó nada; `lista` dice qué corregir."""

    def __init__(self, lista):
        super().__init__("\n".join(lista))
        self.lista = lista


@contextmanager
def escribir():
    """Transacción para guardar. Solo la abre un administrador, aunque la página muestre algo que ya no le toca."""
    with db.engine().begin() as c:
        if not auth.puede_guardar(c):
            raise ConErrores(["Tu acceso no permite hacer cambios."])
        yield c


def tabla(nombre) -> pd.DataFrame:
    """La tabla con nombres en lugar de ids de empresa y modelo."""
    d = TABLAS[nombre]
    campos = ["t.id"] + [f"{c}.nombre AS {c}" if c in d["ref"] else f"t.{c}" for c in d["cols"]] + ["t.activo"]
    unir = "".join(f" JOIN {destino} {c} ON {c}.id = t.{COL_ID[c]}" for c, destino in d["ref"].items())
    orden = ", ".join(f"{c}.nombre" if c in d["ref"] else f"t.{c}" for c in d["clave"])
    return db.leer(f"SELECT {', '.join(campos)} FROM {nombre} t{unir} ORDER BY {orden}, t.id")


def _texto(v):
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return ""
    return str(v).strip()


def _activo(v):
    if isinstance(v, str):
        t = v.strip().lower()
        return {"": True, "sí": True, "si": True, "true": True, "verdadero": True, "1": True,
                "no": False, "false": False, "falso": False, "0": False}.get(t)
    return True if v is None or pd.isna(v) else bool(v)


def _revisar(nombre, fila, ids):
    """Devuelve (valores para la base, errores) de una fila. Una columna opcional que no viene no se toca."""
    d, v, mal = TABLAS[nombre], {}, []
    for col in d["cols"]:
        if col not in fila and col not in d["oblig"]:
            continue
        t = _texto(fila.get(col))
        if col in d["oblig"] and not t:
            mal.append(f"falta {col}")
        elif col in d["ref"]:
            t = t if t in ids[col] else next((n for n in ids[col] if _igual(n) == _igual(t)), t)
            if t not in ids[col]:
                mal.append(f"no existe la empresa «{t}»" if col == "empresa" else
                           f"no existe el modelo «{t}»; carga primero su checklist")
            v[COL_ID[col]] = ids[col].get(t)
        elif col == "orden":
            if not re.fullmatch(r"\d{1,6}(\.0+)?", t):
                mal.append("orden debe ser un número entero")
            else:
                v[col] = int(float(t))
        else:
            v[col] = t or None
            largo = getattr(db.md.tables[nombre].c[col].type, "length", None)
            if largo and len(t) > largo and col != "dni":
                mal.append(f"{col} admite hasta {largo} caracteres")
    if v.get("dni") and not re.fullmatch(r"[0-9]{8}", v["dni"]):
        mal.append(f"el DNI «{v['dni']}» debe tener 8 dígitos (en Excel, use formato Texto para no perder los ceros)")
    if v.get("ruc") and not re.fullmatch(r"[0-9]{11}", v["ruc"]):
        mal.append("el RUC debe tener 11 dígitos")
    if "activo" in fila:
        v["activo"] = _activo(fila["activo"])
        if v["activo"] is None:
            mal.append("activo debe ser Sí o No")
    return v, mal


def guardar(nombre, filas, por_clave=False):
    """Guarda todas las filas o ninguna. Las que traen id se actualizan y las demás se agregan.
    Con por_clave (Excel), una fila cuya clave ya existe actualiza la existente. Devuelve (nuevas, cambiadas)."""
    try:
        with escribir() as c:
            return _guardar(c, nombre, filas, por_clave)
    except IntegrityError as e:
        raise ConErrores([f"Ya existe otra fila con el mismo valor de {' y '.join(TABLAS[nombre]['clave'])}."]) from e


def _guardar(c, nombre, filas, por_clave):
    d, t = TABLAS[nombre], db.md.tables[nombre]
    en_base = [COL_ID.get(x, x) for x in d["clave"]]
    errores, vistos, nuevas, cambiadas = [], {}, 0, 0
    ids = {col: {n: i for i, n in c.execute(select(db.md.tables[x].c.id, db.md.tables[x].c.nombre))}
           for col, x in d["ref"].items()}
    # si la clave se repite (una tarea activa y otra inactiva con el mismo orden), manda la activa
    actuales = {f["id"]: dict(f) for f in c.execute(select(t).order_by(t.c.activo, t.c.id.desc())).mappings()}
    por = {tuple(f[k] for k in en_base): i for i, f in actuales.items()}
    for n, fila in enumerate(filas, start=2 if por_clave else 1):
        v, mal = _revisar(nombre, fila, ids)
        n, clave = fila.get("fila", n), tuple(v.get(k) for k in en_base)
        if not mal and v.get("activo", True):
            if clave in vistos:
                mal.append(f"repite {' y '.join(d['clave'])} de la fila {vistos[clave]}")
            vistos.setdefault(clave, n)
        if mal:
            errores.append(f"Fila {n}: {'; '.join(mal)}.")
            continue
        fid = por.get(clave) if por_clave else fila.get("id")
        if fid is None or pd.isna(fid):
            nuevas += 1
            if not errores:
                c.execute(insert(t).values(**v))
        elif any(actuales[int(fid)][k] != x for k, x in v.items()):
            cambiadas += 1
            if not errores:
                c.execute(update(t).where(t.c.id == int(fid)).values(**v))
    if errores:
        raise ConErrores(errores)
    return nuevas, cambiadas


# ---------- Excel ----------
def _excel(hojas: dict) -> bytes:
    salida = io.BytesIO()
    with pd.ExcelWriter(salida, engine="openpyxl") as w:
        for hoja, df in hojas.items():
            df.to_excel(w, sheet_name=hoja, index=False)
            ws = w.sheets[hoja]
            ws.freeze_panes = "A2"
            for col in ws.columns:
                ws.column_dimensions[col[0].column_letter].width = min(
                    50, max(len(str(x.value)) if x.value is not None else 0 for x in col) + 3)
                for x in col:
                    if x.data_type == "f":  # un comentario que empieza con «=» es texto, no una fórmula
                        x.data_type = "s"
                    if col[0].value in ("dni", "ot", "OT", PEDIDOS["codigo"]):
                        x.number_format = "@"
    return salida.getvalue()


def excel_tabla(nombre) -> bytes:
    """Lo que hay en la base, con el mismo formato que acepta cargar_excel. Sirve de modelo."""
    df = tabla(nombre).drop(columns="id")
    df["activo"] = df["activo"].astype(bool).map({True: "Sí", False: "No"})  # SQLite devuelve 1 y 0
    if nombre == "inspectores" and len(df) < 200:  # filas vacías con formato Texto, para escribir DNI con ceros
        df = df.reindex(range(200))
    return _excel({nombre: df})


def _leer_excel(archivo, obligatorias, columnas):
    try:
        df = pd.read_excel(archivo, dtype=str, engine="openpyxl", keep_default_na=False)
    except Exception as e:  # noqa: BLE001 - archivo dañado o que no es Excel
        raise ConErrores(["No se pudo leer el archivo. Debe ser un Excel (.xlsx)."]) from e
    sin_tilde = str.maketrans("áéíóú", "aeiou")
    df.columns = [str(c).strip().lower().translate(sin_tilde).replace(" ", "_") for c in df.columns]
    if "modelo" not in df and "plantilla" in df:  # así se llamaba la columna en los primeros archivos
        df = df.rename(columns={"plantilla": "modelo"})
    for col, tabla_ in (("empresa", "empresas"), ("modelo", "plantillas")):  # también acepta los ids
        if col in columnas and col not in df and COL_ID[col] in df:
            nombres = {str(i): n for i, n in db.leer(f"SELECT id, nombre FROM {tabla_}").itertuples(index=False)}
            df[col] = df[COL_ID[col]].map(lambda x, n=nombres: n.get(x.strip(), x))
    faltan = [c for c in obligatorias if c not in df]
    if faltan:
        raise ConErrores([f"Faltan columnas: {', '.join(faltan)}."])
    filas = [f for f in df.to_dict("records") if any(_texto(f.get(c)) for c in columnas)]
    if not filas:
        raise ConErrores(["El archivo no tiene filas."])
    return filas


def cargar_excel(nombre, archivo):
    """Agrega o actualiza las filas del archivo; las que no están en él no cambian."""
    d = TABLAS[nombre]
    return guardar(nombre, _leer_excel(archivo, d["oblig"], d["cols"]), por_clave=True)


def cargar_checklist(archivo, equipo_id=None):
    """Carga tareas desde Excel. El archivo trae el checklist completo: las tareas que ya no están se desactivan.

    Sin equipo_id, la columna modelo dice a cuál va cada tarea, y se crean los modelos que falten.
    Con equipo_id, todo el archivo es de ese equipo, que pasa a tener su modelo propio «MODELO · CÓDIGO».
    Devuelve (nombres de los modelos, número de tareas activas).
    """
    q, p, t = db.equipos, db.plantillas, db.tareas
    filas = _leer_excel(archivo, ["descripcion"] + ([] if equipo_id else ["modelo"]),
                        ["descripcion"] if equipo_id else ["modelo", "descripcion"])
    with escribir() as c:
        if equipo_id:
            codigo, propio = c.execute(select(q.c.codigo, p.c.nombre).join(p, p.c.id == q.c.plantilla_id)
                                       .where(q.c.id == equipo_id)).one()
            if not propio.endswith(f" · {codigo}"):  # si ya tenía el suyo, se reemplaza
                propio = f"{propio} · {codigo}"
        cuenta = {}
        for f in filas:
            f["modelo"] = propio if equipo_id else _texto(f["modelo"])
            cuenta[f["modelo"]] = cuenta.get(f["modelo"], 0) + 1
            f.setdefault("activo", "Sí")
            f["orden"] = _texto(f.get("orden")) or str(cuenta[f["modelo"]])  # sin orden: el del archivo
        nombres = [n for n in cuenta if n]
        hay = {n: i for i, n in c.execute(select(p.c.id, p.c.nombre))}
        tipos = {f["modelo"]: _texto(f.get("tipo_equipo")) or None for f in reversed(filas)}
        for n in nombres:
            if len(n) > 120:
                raise ConErrores([f"El nombre del modelo «{n[:30]}…» admite hasta 120 caracteres."])
            if n not in hay:
                hay[n] = c.execute(insert(p).values(nombre=n, tipo_equipo=tipos[n], activo=True)).inserted_primary_key[0]
        c.execute(update(t).where(t.c.plantilla_id.in_([hay[n] for n in nombres])).values(activo=False))
        _guardar(c, "tareas", filas, por_clave=True)
        if equipo_id:
            c.execute(update(q).where(q.c.id == equipo_id).values(plantilla_id=hay[nombres[0]]))
    return nombres, sum(_activo(f.get("activo")) is True for f in filas)


def modelo_checklist(por_equipo=False) -> bytes:
    """Excel de ejemplo para cargar_checklist."""
    filas = [("Revisar luces delanteras y posteriores", 1), ("Revisar presión de neumáticos", 2)]
    df = pd.DataFrame([{"modelo": "Camioneta", "orden": o, "descripcion": x} for x, o in filas])
    return _excel({"checklist": df.drop(columns="modelo") if por_equipo else df})


# ---------- programa semanal ----------
O = db.ots
COLS_OT = ["ot", "empresa", "equipo", "fecha_limite", "unidad", "ubicacion"]
# Títulos que se reconocen en las hojas del programa, ya sin tildes ni mayúsculas
TITULOS_OT = {"ot": "ot", "n ot": "ot", "numero de ot": "ot", "equipo": "equipo", "fecha": "fecha_limite",
              "fecha limite": "fecha_limite", "e.e. encargada": "empresa", "empresa": "empresa", "unidad": "unidad",
              "ubicacion": "ubicacion", "cumplimiento": "cumplimiento"}
TITULOS_MAESTRO = {"equipo": "codigo", "empresa responsable": "empresa", "modelo": "modelo", "flota": "nombre",
                   "unidad": "unidad", "zona": "ubicacion", "operatividad": "activo"}


def _igual(v):
    """Para comparar nombres sin fijarse en mayúsculas, tildes ni espacios de más."""
    t = unicodedata.normalize("NFD", _texto(v).casefold())
    return " ".join("".join(x for x in t if not unicodedata.combining(x)).split())


def _numero(v):
    return re.sub(r"\.0+$", "", _texto(v))


def _fecha(v):
    """AAAA-MM-DD, o None si no se entiende. Acepta fechas de Excel y textos como 31/12/2026."""
    if hasattr(v, "strftime") and not pd.isna(v):
        return v.strftime("%Y-%m-%d")
    for formato in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(_texto(v)[:10], formato).date().isoformat()
        except ValueError:
            pass
    return None


def lunes(iso: str) -> str:
    d = date.fromisoformat(iso)
    return (d - timedelta(days=d.weekday())).isoformat()


def nombre_semana(ini: str) -> str:
    d = date.fromisoformat(ini)
    return f"Semana {d.isocalendar().week}: {d:%d/%m} al {d + timedelta(days=6):%d/%m/%Y}"


def _bloque(hoja, titulos, obligatorios):
    """Filas de la tabla de una hoja, busque donde esté su encabezado, hasta la primera fila vacía. Si un título se
    repite vale el primero, y las demás columnas se ignoran. None si la hoja no tiene esa tabla."""
    donde, filas = None, []
    for n, celdas in enumerate(hoja.iter_rows(values_only=True), start=1):
        if donde is None:
            columnas = {}
            for j, v in enumerate(celdas):
                if titulos.get(_igual(v)):
                    columnas.setdefault(titulos[_igual(v)], j)
            if obligatorios <= columnas.keys():
                donde = columnas
            elif n == 30:
                return None
            continue
        fila = {k: celdas[j] for k, j in donde.items()}
        if not any(_texto(v) for v in fila.values()):
            break
        filas.append({**fila, "fila": n})
    return filas if donde else None


def leer_programa(datos: bytes) -> dict:
    """{"semanas": [...], "maestro": filas de la hoja DATOS}. Cada hoja con las columnas Equipo, OT y FECHA es una semana,
    con sus filas y lo que no se carga: las que ya dicen EJECUTADO, las que no tienen OT y las repetidas."""
    try:
        libro = load_workbook(io.BytesIO(datos), data_only=True)
    except Exception as e:  # noqa: BLE001 - archivo dañado o que no es Excel
        raise ConErrores(["No se pudo leer el archivo. Debe ser un Excel (.xlsx)."]) from e
    semanas, maestro = [], []
    for hoja in libro.worksheets:
        filas = _bloque(hoja, TITULOS_OT, {"equipo", "ot", "fecha_limite"})
        if filas is None:
            maestro = maestro or _bloque(hoja, TITULOS_MAESTRO, {"codigo", "empresa", "modelo"}) or []
            continue
        s = {"hoja": hoja.title, "filas": {}, "ejecutadas": [], "sin_numero": [], "repetidas": []}
        for f in filas:
            numero = _numero(f["ot"])
            if not numero and not _texto(f["equipo"]):
                continue
            if not numero:
                s["sin_numero"].append(_texto(f["equipo"]))
            elif _igual(f.pop("cumplimiento", "")) == "ejecutado":
                s["ejecutadas"].append(numero)
            else:
                antes = s["filas"].get(numero)
                if antes and _igual(antes["equipo"]) != _igual(f["equipo"]):
                    raise ConErrores([f"Hoja {hoja.title}: la OT {numero} está en las filas {antes['fila']} y {f['fila']} "
                                      "con equipos distintos. Una OT es de un solo equipo."])
                if antes:
                    s["repetidas"].append(numero)
                s["filas"][numero] = f  # si se repite, vale la última fecha
        s["filas"] = list(s["filas"].values())
        inicios = [lunes(d) for d in (_fecha(f["fecha_limite"]) for f in filas) if d]
        s["inicio"] = max(set(inicios), key=inicios.count) if inicios else None
        semanas.append(s)
    return {"semanas": semanas, "maestro": maestro}


def _por_nombre(c, tabla_, columna="nombre"):
    """{nombre comparable: (id, nombre)}"""
    t = db.md.tables[tabla_]
    return {_igual(n): (i, n) for i, n in c.execute(select(t.c.id, t.c[columna]).order_by(t.c.id.desc()))}


def por_agregar(filas, maestro) -> dict:
    """Lo que nombra el archivo y no está en la app: empresas, y equipos de la hoja DATOS (o de ningún lado)."""
    with db.engine().connect() as c:
        hay, emp = _por_nombre(c, "equipos", "codigo"), _por_nombre(c, "empresas")
    en_maestro = {_igual(m["codigo"]): m for m in maestro}
    nuevos = {_igual(f["equipo"]): f["equipo"] for f in filas if _texto(f["equipo"]) and _igual(f["equipo"]) not in hay}
    agregar = [en_maestro[k] for k in nuevos if k in en_maestro]
    nombradas = {_igual(f.get("empresa")): _texto(f.get("empresa")) for f in [*filas, *agregar] if _texto(f.get("empresa"))}
    return {"equipos": agregar, "equipos_sin_datos": [e for k, e in nuevos.items() if k not in en_maestro],
            "empresas": sorted(n for k, n in nombradas.items() if k not in emp)}


def _crear_empresas(c, nombres):
    hay = _por_nombre(c, "empresas")
    for n in nombres:
        if _igual(n) not in hay:
            c.execute(insert(db.empresas).values(nombre=n, activo=True))


def _guardar_maestro(c, filas):
    """Agrega o actualiza equipos con las filas de la hoja DATOS. Crea los modelos que falten, sin checklist todavía.
    Al que ya existe se le respeta el nombre y, si lo tiene, su modelo propio. Devuelve (nuevos, cambiados)."""
    p = db.plantillas
    hay = {_igual(f.codigo): f for f in c.execute(select(db.equipos.c.codigo, db.equipos.c.nombre, p.c.nombre.label("modelo"))
                                                  .join(p, p.c.id == db.equipos.c.plantilla_id))}
    modelos, listas = _por_nombre(c, "plantillas"), []
    for f in filas:
        v = {k: _texto(x) for k, x in f.items() if k != "fila"}
        if v["modelo"] and _igual(v["modelo"]) not in modelos:
            c.execute(insert(p).values(nombre=v["modelo"], tipo_equipo=v.get("nombre") or None, activo=True))
            modelos = _por_nombre(c, "plantillas")
        v["modelo"] = modelos.get(_igual(v["modelo"]), (None, ""))[1]
        v["nombre"] = v.get("nombre") or v["modelo"]
        if "activo" in v:
            v["activo"] = _igual(v["activo"]) != "baja"
        actual = hay.get(_igual(v["codigo"]))
        if actual:
            v["codigo"], v["nombre"] = actual.codigo, actual.nombre
            if actual.modelo == f"{v['modelo']} · {actual.codigo}":
                v["modelo"] = actual.modelo
        listas.append({**v, "fila": f["fila"]})
    return _guardar(c, "equipos", listas, por_clave=True)


def cargar_maestro(filas, crear=()):
    """Equipos desde la hoja DATOS del programa; `crear` son las empresas que se agregan antes."""
    with escribir() as c:
        _crear_empresas(c, crear)
        return _guardar_maestro(c, filas)


def cargar_semana(semana, maestro, creada_por, crear=()):
    """Guarda las OT de una semana del programa y agrega desde la hoja DATOS los equipos que falten. Todo o nada.
    Devuelve (nuevas, cambiadas, omitidas, OT de esa semana que siguen pendientes en la app y ya no están en la hoja)."""
    falta = por_agregar(semana["filas"], maestro)
    with escribir() as c:
        _crear_empresas(c, crear)
        if falta["equipos"]:
            _guardar_maestro(c, falta["equipos"])
        r = _guardar_ots(c, semana["filas"], creada_por, por_clave=True)
        q = select(O.c.numero).join(I, I.c.ot_id == O.c.id).where(I.c.estado == "Pendiente").order_by(O.c.numero)
        if semana["inicio"]:
            fin = (date.fromisoformat(semana["inicio"]) + timedelta(days=7)).isoformat()
            q = q.where(O.c.fecha_limite >= semana["inicio"], O.c.fecha_limite < fin)
        en_hoja = {_numero(f["ot"]) for f in semana["filas"]} | set(semana["ejecutadas"])
        fuera = [n for n in c.execute(q).scalars() if n not in en_hoja]
    return *r, fuera


def tabla_ots(inicio=None, todas=False) -> pd.DataFrame:
    """OT activas, de la semana que empieza en `inicio` o de todas. Con todas=True, también las desactivadas."""
    df = db.leer("""
SELECT o.id, o.numero AS ot, m.nombre AS empresa, e.codigo AS equipo, o.fecha_limite, o.unidad, o.ubicacion,
  i.estado, i.iniciada, a.nombre AS inicio, n.nombre AS envio, o.activo
FROM ots o JOIN equipos e ON e.id = o.equipo_id JOIN empresas m ON m.id = o.empresa_id
LEFT JOIN inspecciones i ON i.ot_id = o.id LEFT JOIN inspectores a ON a.id = i.iniciada_por
LEFT JOIN inspectores n ON n.id = i.inspector_id ORDER BY o.fecha_limite, m.nombre, o.numero""")
    df["activo"] = df["activo"].astype(bool)
    df["situacion"] = [f"Realizada por {n}" if e == "Realizada" else f"En curso, {a}" if pd.notna(i) else
                       "Pendiente" if e == "Pendiente" else "Desactivada"
                       for e, i, a, n in zip(df["estado"], df["iniciada"], df["inicio"], df["envio"])]
    if inicio:
        df = df[df["fecha_limite"].map(lunes) == inicio]
    if not todas:
        df = df[df["activo"]]
    return df[["id", *COLS_OT, "situacion", "activo"]].reset_index(drop=True)


def semanas() -> list[str]:
    """Lunes de cada semana con OT, de la más reciente a la más antigua."""
    return sorted({lunes(f) for f in db.leer("SELECT DISTINCT fecha_limite FROM ots")["fecha_limite"]}, reverse=True)


def faltas_semana(inicio=None):
    """(modelos sin checklist, empresas sin trabajadores activos) entre las OT pendientes."""
    df = db.leer("""
SELECT i.fecha_limite, p.nombre AS modelo, m.nombre AS empresa,
  EXISTS (SELECT 1 FROM tareas t WHERE t.plantilla_id = p.id AND t.activo) AS con_checklist,
  EXISTS (SELECT 1 FROM inspectores n WHERE n.empresa_id = m.id AND n.activo) AND m.activo AS con_gente
FROM inspecciones i JOIN equipos e ON e.id = i.equipo_id JOIN plantillas p ON p.id = e.plantilla_id
JOIN empresas m ON m.id = i.empresa_id WHERE i.estado = 'Pendiente'""")
    if inicio:
        df = df[df["fecha_limite"].map(lunes) == inicio]
    return (sorted(df[~df["con_checklist"].astype(bool)]["modelo"].unique()),
            sorted(df[~df["con_gente"].astype(bool)]["empresa"].unique()))


def guardar_ots(filas, creada_por):
    """Guarda lo editado en la tabla. Devuelve (nuevas, cambiadas, omitidas)."""
    with escribir() as c:
        return _guardar_ots(c, filas, creada_por)


def _guardar_ots(c, filas, creada_por, por_clave=False):
    """Guarda las OT y deja al día sus inspecciones. Si una fila tiene un error, no se guarda ninguna.

    Cada OT activa tiene su inspección. Al cambiar su equipo, empresa o fecha, la inspección pendiente cambia también,
    así que reprogramarla no la duplica, y al desactivarla se quita. Lo ya empezado no se pierde: con borrador solo
    cambian la fecha y el lugar, y una realizada no cambia. Esas filas se devuelven en la lista de omitidas.
    """
    equipos, emp = _por_nombre(c, "equipos", "codigo"), _por_nombre(c, "empresas")
    empresa_de = dict(c.execute(select(db.equipos.c.id, db.equipos.c.empresa_id)).all())
    actuales = {f["id"]: dict(f) for f in c.execute(select(O).with_for_update()).mappings()}
    por = {f["numero"]: i for i, f in actuales.items()}
    cambios, errores, vistos = [], [], {}
    for n, fila in enumerate(filas, start=1):
        n, v, mal = fila.get("fila", n), {}, []
        v["numero"] = _numero(fila.get("ot"))
        if not v["numero"]:
            mal.append("falta la OT")
        elif len(v["numero"]) > 20:
            mal.append("la OT admite hasta 20 caracteres")
        codigo, empresa = _texto(fila.get("equipo")), _texto(fila.get("empresa"))
        v["equipo_id"] = equipos.get(_igual(codigo), (None,))[0]
        if v["equipo_id"] is None:
            mal.append(f"no existe el equipo «{codigo}»" if codigo else "falta el equipo")
        v["empresa_id"] = emp.get(_igual(empresa), (None,))[0] if empresa else empresa_de.get(v["equipo_id"])
        if empresa and v["empresa_id"] is None:
            mal.append(f"no existe la empresa «{empresa}»")
        v["fecha_limite"] = _fecha(fila.get("fecha_limite"))
        if v["fecha_limite"] is None:
            t = _texto(fila.get("fecha_limite"))
            mal.append(f"no se entiende la fecha «{t}»; usa DD/MM/AAAA" if t else "falta la fecha")
        for k in ("unidad", "ubicacion"):
            if k in fila:
                v[k] = _texto(fila[k])[:120] or None
        if "activo" in fila:
            v["activo"] = _activo(fila["activo"])
        fid = por.get(v["numero"]) if por_clave else fila.get("id")
        fid = None if fid is None or pd.isna(fid) else int(fid)
        if v["numero"] and v["numero"] in vistos:
            mal.append(f"repite la OT de la fila {vistos[v['numero']]}")
        elif por.get(v["numero"], fid) != fid:
            mal.append(f"la OT {v['numero']} ya está registrada con el equipo "
                       + next(cod for i, cod in equipos.values() if i == actuales[por[v["numero"]]]["equipo_id"]))
        vistos.setdefault(v["numero"], n)
        if mal:
            errores.append(f"Fila {n}: {'; '.join(mal)}.")
        else:
            cambios.append((fid, v))
    if errores:
        raise ConErrores(errores)

    nuevas, cambiadas, omitidas = 0, 0, []
    for fid, v in cambios:
        if fid is None:
            fid = c.execute(insert(O).values(**{"activo": True, **v})).inserted_primary_key[0]
            nuevas += 1
        else:
            distinto = {k for k, x in v.items() if actuales[fid][k] != x}
            if por_clave and not actuales[fid]["activo"]:
                omitidas.append(f"OT {v['numero']} (está desactivada)")
                continue
            if not distinto:
                continue
            f = c.execute(select(I.c.estado, I.c.iniciada).where(I.c.ot_id == fid).with_for_update()).first()
            if f and (f.estado == "Realizada" or (f.iniciada and distinto - {"fecha_limite", "unidad", "ubicacion"})):
                omitidas.append(f"OT {actuales[fid]['numero']} "
                                + ("(ya fue realizada)" if f.estado == "Realizada" else "(ya tiene respuestas guardadas)"))
                continue
            c.execute(update(O).where(O.c.id == fid).values(**v))
            cambiadas += 1
        _sincronizar(c, fid, creada_por)
    return nuevas, cambiadas, omitidas


def _sincronizar(c, ot_id, creada_por):
    """Crea, actualiza o quita la inspección de una OT según lo que dice la OT."""
    o = c.execute(select(O).where(O.c.id == ot_id)).mappings().one()
    if not o["activo"]:
        c.execute(delete(I).where(I.c.ot_id == ot_id, I.c.estado == "Pendiente", I.c.iniciada.is_(None)))
        return
    v = {k: o[k] for k in ("empresa_id", "equipo_id", "fecha_limite")}
    if not c.execute(update(I).where(I.c.ot_id == ot_id).values(**v)).rowcount:
        c.execute(insert(I).values(ot_id=ot_id, estado="Pendiente", creada_por=creada_por, **v))


def excel_ots(inicio=None) -> bytes:
    """Las OT de una semana, con el formato que acepta leer_programa."""
    df = tabla_ots(inicio)[COLS_OT]
    df["fecha_limite"] = df["fecha_limite"].map(vista.fecha)
    return _excel({"OT": df.rename(columns={"empresa": "E.E. Encargada", "equipo": "Equipo", "ot": "OT",
                                            "fecha_limite": "FECHA", "unidad": "Unidad", "ubicacion": "Ubicación"})})


# ---------- inspecciones creadas antes de usar OT ----------
def sin_ot() -> pd.DataFrame:
    """Pendientes sin OT, con y sin borrador."""
    return db.leer("""
SELECT i.id, n.nombre AS inspector, m.nombre AS empresa, e.codigo, e.nombre AS equipo, i.fecha_limite, i.iniciada
FROM inspecciones i JOIN empresas m ON m.id = i.empresa_id LEFT JOIN inspectores n ON n.id = i.inspector_id
JOIN equipos e ON e.id = i.equipo_id
WHERE i.estado = 'Pendiente' AND i.ot_id IS NULL ORDER BY i.fecha_limite, n.nombre, e.codigo""")


def quitar(ids) -> int:
    """Quita solo las pendientes sin borrador, aunque alguna se haya iniciado mientras tanto."""
    with escribir() as c:
        return c.execute(delete(I).where(and_(
            I.c.id.in_([int(i) for i in ids]), I.c.ot_id.is_(None), I.c.estado == "Pendiente", I.c.iniciada.is_(None),
            ~exists().where(R.c.inspeccion_id == I.c.id), ~exists().where(E.c.inspeccion_id == I.c.id)))).rowcount


# ---------- resultados ----------
def realizadas() -> pd.DataFrame:
    df = db.leer("""
SELECT i.id, o.numero AS ot, i.realizada, i.fecha_limite, m.nombre AS empresa, n.nombre AS inspector, n.dni,
  a.nombre AS iniciada_por, e.codigo, e.nombre AS equipo,
  p.nombre AS modelo, i.horometro, i.kilometraje,
  (SELECT COUNT(*) FROM resultados r WHERE r.inspeccion_id = i.id) AS tareas,
  (SELECT COUNT(*) FROM resultados r WHERE r.inspeccion_id = i.id AND r.resultado = 'Disconforme') AS disconformes
FROM inspecciones i JOIN inspectores n ON n.id = i.inspector_id JOIN empresas m ON m.id = i.empresa_id
LEFT JOIN inspectores a ON a.id = i.iniciada_por
JOIN equipos e ON e.id = i.equipo_id JOIN plantillas p ON p.id = e.plantilla_id
LEFT JOIN ots o ON o.id = i.ot_id
WHERE i.estado = 'Realizada' ORDER BY i.realizada DESC, i.id DESC""")
    df["realizada"] = pd.to_datetime(df["realizada"])
    df["mes"] = df["realizada"].dt.strftime("%Y-%m")
    df["resultado"] = df["disconformes"].map(lambda n: "Disconforme" if n else "Conforme")
    return df


PEDIDOS = {"codigo": "Código SAP / N.º de parte", "material": "Material", "cantidad": "Cantidad", "ot": "OT",
           "equipo": "Equipo", "modelo": "Modelo", "empresa": "Empresa", "unidad": "Unidad", "ubicacion": "Ubicación",
           "pedido_por": "Pedido por", "creado": "Fecha", "inspeccion": "Inspección"}


def pedidos(insp_id=None) -> pd.DataFrame:
    """Los de una inspección o todos, del más reciente al más antiguo, también los de inspecciones sin enviar."""
    df = db.leer("""
SELECT d.id, d.inspeccion_id, d.codigo, d.material, d.cantidad, o.numero AS ot, e.codigo AS equipo, p.nombre AS modelo,
  m.nombre AS empresa, COALESCE(o.unidad, e.unidad) AS unidad, COALESCE(o.ubicacion, e.ubicacion) AS ubicacion,
  n.nombre AS pedido_por, d.creado, CASE WHEN i.estado = 'Realizada' THEN 'Enviada' ELSE 'En curso' END AS inspeccion
FROM pedidos d JOIN inspecciones i ON i.id = d.inspeccion_id JOIN equipos e ON e.id = i.equipo_id
JOIN plantillas p ON p.id = e.plantilla_id JOIN empresas m ON m.id = i.empresa_id
JOIN inspectores n ON n.id = d.pedido_por LEFT JOIN ots o ON o.id = i.ot_id
ORDER BY d.creado DESC, d.id DESC""")
    df["creado"] = pd.to_datetime(df["creado"])
    return df if insp_id is None else df[df["inspeccion_id"] == insp_id]


def excel_pedidos(df) -> bytes:
    return _excel({"Pedidos": df[list(PEDIDOS)].rename(columns=PEDIDOS)})


def por_revisar() -> pd.DataFrame:
    """Lo que llegó de los celulares y no quedó como la inspección de su OT. `contenido` trae lo que se registró."""
    df = db.leer("""
SELECT v.id, v.inspeccion_id, v.recibido, v.estado, v.contenido, n.nombre AS inspector, m.nombre AS empresa
FROM envios_movil v JOIN inspectores n ON n.id = v.inspector_id JOIN empresas m ON m.id = n.empresa_id
WHERE NOT v.revisado AND v.contenido IS NOT NULL ORDER BY v.recibido DESC, v.id""")
    df["contenido"] = df["contenido"].map(json.loads)
    df["recibido"] = pd.to_datetime(df["recibido"])
    return df


def marcar_revisado(envio_id):
    with escribir() as c:
        c.execute(update(db.envios_movil).where(db.envios_movil.c.id == envio_id).values(revisado=True))


def detalle(insp_id):
    """(tareas, fotos) de una inspección."""
    return (db.leer("SELECT tarea_id, orden, descripcion, resultado, comentario FROM resultados "
                    "WHERE inspeccion_id = :i ORDER BY orden, id", i=int(insp_id)),
            db.leer("SELECT tarea_id, ruta, origen, fecha_foto FROM evidencias WHERE inspeccion_id = :i ORDER BY id",
                    i=int(insp_id)))


def excel_resultados(df) -> bytes:
    """Hojas con las inspecciones filtradas, cada una de sus tareas y sus pedidos."""
    tareas = db.leer("SELECT inspeccion_id AS id, orden, descripcion, resultado, comentario FROM resultados "
                     "ORDER BY inspeccion_id, orden, id")
    datos = tareas.merge(df[["id", "ot", "codigo", "inspector", "realizada"]], on="id")
    de_ellas = pedidos()
    de_ellas = de_ellas[de_ellas["inspeccion_id"].isin(df["id"])]
    return _excel({"Inspecciones": df.drop(columns="mes"), "Tareas": datos,
                   "Pedidos": de_ellas[["inspeccion_id", *PEDIDOS]].rename(columns={"inspeccion_id": "id", **PEDIDOS})})


def guardar_parametros(amarillo, verde, max_fotos, pedir_codigo):
    if not 0 < amarillo < verde <= 100:
        raise ConErrores(["El corte amarillo debe ser menor que el verde, y ambos estar entre 1 y 100."])
    with escribir() as c:
        for k, v in {"corte_amarillo": amarillo, "corte_verde": verde, "max_fotos_prueba": max_fotos,
                     "pedir_codigo_empresa": "Sí" if pedir_codigo else "No"}.items():
            c.execute(update(db.parametros).where(db.parametros.c.clave == k).values(valor=str(v)))
