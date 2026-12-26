"""Lógica de Administración: guardar tablas editadas, cargar desde Excel, OT y exportar resultados."""
import io
import re
from datetime import datetime

import pandas as pd
from sqlalchemy import and_, delete, exists, insert, select, update
from sqlalchemy.exc import IntegrityError

from core import db, vista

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
        with db.engine().begin() as c:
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
        clave = tuple(v.get(k) for k in en_base)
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
                    if col[0].value in ("dni", "ot"):
                        x.number_format = "@"
    return salida.getvalue()


def excel_tabla(nombre) -> bytes:
    """Lo que hay en la base, con el mismo formato que acepta cargar_excel. Sirve de modelo."""
    df = tabla(nombre).drop(columns="id")
    df["activo"] = df["activo"].astype(bool).map({True: "Sí", False: "No"})  # SQLite devuelve 1 y 0
    if nombre == "inspectores" and len(df) < 200:  # filas vacías con formato Texto, para escribir DNI con ceros
        df = df.reindex(range(200))
    return _excel({nombre: df})


def _leer_excel(archivo, obligatorias, columnas, alias=None):
    try:
        df = pd.read_excel(archivo, dtype=str, engine="openpyxl", keep_default_na=False)
    except Exception as e:  # noqa: BLE001 - archivo dañado o que no es Excel
        raise ConErrores(["No se pudo leer el archivo. Debe ser un Excel (.xlsx)."]) from e
    sin_tilde = str.maketrans("áéíóú", "aeiou")
    df.columns = [str(c).strip().lower().translate(sin_tilde).replace(" ", "_") for c in df.columns]
    for otro, col in (alias or {}).items():
        if otro in df and col not in df:
            df = df.rename(columns={otro: col})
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
    with db.engine().begin() as c:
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


# ---------- órdenes de trabajo ----------
O = db.ots
# Otros títulos que se aceptan en el Excel de OT
ALIAS_OT = {"numero": "ot", "numero_ot": "ot", "numero_de_ot": "ot", "n_ot": "ot", "codigo": "equipo",
            "codigo_equipo": "equipo", "codigo_de_equipo": "equipo", "dni": "trabajador", "inspector": "trabajador",
            "responsable": "trabajador", "fecha": "fecha_limite"}
COLS_OT = ["ot", "equipo", "fecha_limite", "trabajador", "descripcion"]


def trabajadores() -> dict:
    """{«NOMBRE · DNI»: id} de los que pueden recibir inspecciones."""
    df = db.leer("""SELECT i.id, i.nombre, i.dni FROM inspectores i JOIN empresas e ON e.id = i.empresa_id
                    WHERE i.activo AND e.activo ORDER BY i.nombre, i.dni""")
    return {f"{f.nombre} · {f.dni}": f.id for f in df.itertuples()}


def tabla_ots(todas=False) -> pd.DataFrame:
    """OT activas sin realizar o, con todas=True, también las realizadas y las desactivadas."""
    df = db.leer("""
SELECT o.id, o.numero AS ot, e.codigo AS equipo, o.fecha_limite, n.nombre, n.dni, o.descripcion, i.estado, i.iniciada, o.activo
FROM ots o JOIN equipos e ON e.id = o.equipo_id LEFT JOIN inspectores n ON n.id = o.inspector_id
LEFT JOIN inspecciones i ON i.ot_id = o.id ORDER BY o.fecha_limite, o.numero, e.codigo""")
    df["activo"] = df["activo"].astype(bool)
    df["trabajador"] = [f"{n} · {d}" if isinstance(d, str) else None for n, d in zip(df["nombre"], df["dni"])]
    df["situacion"] = ["Realizada" if e == "Realizada" else "Con borrador" if pd.notna(i) else
                       "Pendiente" if e == "Pendiente" else "Sin trabajador" if a else "Desactivada"
                       for e, i, a in zip(df["estado"], df["iniciada"], df["activo"])]
    if not todas:
        df = df[df["activo"] & (df["situacion"] != "Realizada")]
    return df[["id", *COLS_OT, "situacion", "activo"]].reset_index(drop=True)


def _fecha(v):
    """AAAA-MM-DD, o None si no se entiende. Acepta fechas de Excel y textos como 31/12/2026."""
    if hasattr(v, "strftime") and not pd.isna(v):
        return v.strftime("%Y-%m-%d")
    t = _texto(v)
    for formato, largo in (("%Y-%m-%d", 10), ("%d/%m/%Y", 10), ("%d-%m-%Y", 10)):
        try:
            return datetime.strptime(t[:largo], formato).date().isoformat()
        except ValueError:
            pass
    return None


def guardar_ots(filas, creada_por, por_clave=False):
    """Guarda las OT y deja al día sus inspecciones. Si una fila tiene un error, no se guarda ninguna.

    La OT con trabajador crea su inspección. Al cambiar su equipo, trabajador o fecha, la inspección pendiente cambia
    también, y al desactivarla se quita. Lo ya empezado no se pierde: con borrador solo se puede cambiar la fecha o la
    descripción, y una realizada no cambia. Esas filas se devuelven en la lista de omitidas.
    Devuelve (nuevas, cambiadas, omitidas).
    """
    with db.engine().begin() as c:
        equipos = {cod: i for i, cod in c.execute(select(db.equipos.c.id, db.equipos.c.codigo))}
        personas, nombres = {}, {}
        for i, dni, nombre in c.execute(select(db.inspectores.c.id, db.inspectores.c.dni, db.inspectores.c.nombre)):
            personas[dni] = personas[f"{nombre} · {dni}"] = i
            nombres.setdefault(nombre, []).append(i)
        personas.update({n: ids[0] for n, ids in nombres.items() if len(ids) == 1})  # por nombre, si no se repite
        actuales = {f["id"]: dict(f) for f in c.execute(select(O).with_for_update()).mappings()}
        por = {(f["numero"], f["equipo_id"]): i for i, f in actuales.items()}
        cambios, errores, vistos = [], [], {}
        for n, fila in enumerate(filas, start=2 if por_clave else 1):
            v, mal = {}, []
            v["numero"] = re.sub(r"\.0+$", "", _texto(fila.get("ot")))
            if not v["numero"]:
                mal.append("falta la OT")
            elif len(v["numero"]) > 20:
                mal.append("la OT admite hasta 20 caracteres")
            codigo = _texto(fila.get("equipo"))
            v["equipo_id"] = equipos.get(codigo)
            if v["equipo_id"] is None:
                mal.append(f"no existe el equipo «{codigo}»" if codigo else "falta el equipo")
            v["fecha_limite"] = _fecha(fila.get("fecha_limite"))
            if v["fecha_limite"] is None:
                t = _texto(fila.get("fecha_limite"))
                mal.append(f"no se entiende la fecha «{t}»; usa DD/MM/AAAA" if t else "falta la fecha límite")
            if "trabajador" in fila:
                quien = _texto(fila["trabajador"])
                v["inspector_id"] = personas.get(quien)
                if quien and v["inspector_id"] is None:
                    mal.append(f"hay varios trabajadores llamados «{quien}»; usa su DNI" if quien in nombres else
                               f"no existe el trabajador «{quien}»")
            if "descripcion" in fila:
                v["descripcion"] = _texto(fila["descripcion"])[:200] or None
            if "activo" in fila:
                v["activo"] = _activo(fila["activo"])
                if v["activo"] is None:
                    mal.append("activo debe ser Sí o No")
            clave = (v["numero"], v["equipo_id"])
            if not mal and clave in vistos:
                mal.append(f"repite la OT y el equipo de la fila {vistos[clave]}")
            vistos.setdefault(clave, n)
            fid = por.get(clave) if por_clave else fila.get("id")
            fid = None if fid is None or pd.isna(fid) else int(fid)
            if not mal and por.get(clave, fid) != fid:
                mal.append(f"la OT {v['numero']} ya está registrada para {codigo}")
            if mal:
                errores.append(f"Fila {n}: {'; '.join(mal)}.")
            else:
                cambios.append((fid, v, codigo))
        if errores:
            raise ConErrores(errores)

        nuevas, cambiadas, omitidas = 0, 0, []
        for fid, v, codigo in cambios:
            if fid is None:
                fid = c.execute(insert(O).values(**{"activo": True, **v})).inserted_primary_key[0]
                nuevas += 1
            else:
                distinto = {k for k, x in v.items() if actuales[fid][k] != x}
                if not distinto:
                    continue
                f = c.execute(select(I.c.estado, I.c.iniciada).where(I.c.ot_id == fid).with_for_update()).first()
                if f and (f.estado == "Realizada" or (f.iniciada and distinto - {"fecha_limite", "descripcion"})):
                    omitidas.append(f"OT {actuales[fid]['numero']} · {codigo}: "
                                    + ("ya fue realizada" if f.estado == "Realizada" else "tiene un borrador"))
                    continue
                c.execute(update(O).where(O.c.id == fid).values(**v))
                cambiadas += 1
            _sincronizar(c, fid, creada_por)
    return nuevas, cambiadas, omitidas


def _sincronizar(c, ot_id, creada_por):
    """Crea, actualiza o quita la inspección de una OT según lo que dice la OT."""
    o = c.execute(select(O).where(O.c.id == ot_id)).mappings().one()
    if not (o["activo"] and o["inspector_id"]):
        c.execute(delete(I).where(I.c.ot_id == ot_id, I.c.estado == "Pendiente", I.c.iniciada.is_(None)))
        return
    v = {k: o[k] for k in ("inspector_id", "equipo_id", "fecha_limite")}
    if not c.execute(update(I).where(I.c.ot_id == ot_id).values(**v)).rowcount:
        c.execute(insert(I).values(ot_id=ot_id, estado="Pendiente", creada_por=creada_por, **v))


def cargar_ots(archivo, creada_por, fecha_limite=None):
    """fecha_limite se usa en las filas que no traen la suya."""
    filas = _leer_excel(archivo, ["ot", "equipo"] + ([] if fecha_limite else ["fecha_limite"]), COLS_OT, ALIAS_OT)
    for f in filas:
        if fecha_limite and not _texto(f.get("fecha_limite")):
            f["fecha_limite"] = fecha_limite
    return guardar_ots(filas, creada_por, por_clave=True)


def excel_ots() -> bytes:
    """Las OT sin realizar, con el formato que acepta cargar_ots."""
    df = tabla_ots()[COLS_OT]
    df["trabajador"] = df["trabajador"].map(lambda t: t.rsplit(" · ", 1)[1] if isinstance(t, str) else None)
    df["fecha_limite"] = df["fecha_limite"].map(vista.fecha)
    return _excel({"ots": df.rename(columns={"trabajador": "dni"})})


def repartir(ids, trabajador, creada_por):
    """Da un trabajador a varias OT a la vez."""
    df = tabla_ots()
    df = df[df["id"].isin(ids)].assign(trabajador=trabajador)
    return guardar_ots(df.drop(columns="situacion").to_dict("records"), creada_por)


# ---------- inspecciones creadas antes de usar OT ----------
def sin_ot() -> pd.DataFrame:
    """Pendientes sin OT, con y sin borrador."""
    return db.leer("""
SELECT i.id, n.nombre AS inspector, m.nombre AS empresa, e.codigo, e.nombre AS equipo, i.fecha_limite, i.iniciada
FROM inspecciones i JOIN inspectores n ON n.id = i.inspector_id JOIN empresas m ON m.id = n.empresa_id
JOIN equipos e ON e.id = i.equipo_id
WHERE i.estado = 'Pendiente' AND i.ot_id IS NULL ORDER BY i.fecha_limite, n.nombre, e.codigo""")


def quitar(ids) -> int:
    """Quita solo las pendientes sin borrador, aunque alguna se haya iniciado mientras tanto."""
    with db.engine().begin() as c:
        return c.execute(delete(I).where(and_(
            I.c.id.in_([int(i) for i in ids]), I.c.ot_id.is_(None), I.c.estado == "Pendiente", I.c.iniciada.is_(None),
            ~exists().where(R.c.inspeccion_id == I.c.id), ~exists().where(E.c.inspeccion_id == I.c.id)))).rowcount


# ---------- resultados ----------
def realizadas() -> pd.DataFrame:
    df = db.leer("""
SELECT i.id, o.numero AS ot, i.realizada, i.fecha_limite, m.nombre AS empresa, n.nombre AS inspector, n.dni, e.codigo, e.nombre AS equipo,
  p.nombre AS modelo, i.horometro, i.kilometraje,
  (SELECT COUNT(*) FROM resultados r WHERE r.inspeccion_id = i.id) AS tareas,
  (SELECT COUNT(*) FROM resultados r WHERE r.inspeccion_id = i.id AND r.resultado = 'Disconforme') AS disconformes
FROM inspecciones i JOIN inspectores n ON n.id = i.inspector_id JOIN empresas m ON m.id = n.empresa_id
JOIN equipos e ON e.id = i.equipo_id JOIN plantillas p ON p.id = e.plantilla_id
LEFT JOIN ots o ON o.id = i.ot_id
WHERE i.estado = 'Realizada' ORDER BY i.realizada DESC, i.id DESC""")
    df["realizada"] = pd.to_datetime(df["realizada"])
    df["mes"] = df["realizada"].dt.strftime("%Y-%m")
    df["resultado"] = df["disconformes"].map(lambda n: "Disconforme" if n else "Conforme")
    return df


def detalle(insp_id):
    """(tareas, fotos) de una inspección."""
    return (db.leer("SELECT tarea_id, orden, descripcion, resultado, comentario FROM resultados "
                    "WHERE inspeccion_id = :i ORDER BY orden, id", i=int(insp_id)),
            db.leer("SELECT tarea_id, ruta, origen, fecha_foto FROM evidencias WHERE inspeccion_id = :i ORDER BY id",
                    i=int(insp_id)))


def excel_resultados(df) -> bytes:
    """Hoja con las inspecciones filtradas y hoja con cada una de sus tareas."""
    tareas = db.leer("SELECT inspeccion_id AS id, orden, descripcion, resultado, comentario FROM resultados "
                     "ORDER BY inspeccion_id, orden, id")
    datos = tareas.merge(df[["id", "ot", "codigo", "inspector", "realizada"]], on="id")
    return _excel({"Inspecciones": df.drop(columns="mes"), "Tareas": datos})


def guardar_parametros(amarillo, verde, max_fotos, pedir_codigo):
    if not 0 < amarillo < verde <= 100:
        raise ConErrores(["El corte amarillo debe ser menor que el verde, y ambos estar entre 1 y 100."])
    with db.engine().begin() as c:
        for k, v in {"corte_amarillo": amarillo, "corte_verde": verde, "max_fotos_prueba": max_fotos,
                     "pedir_codigo_empresa": "Sí" if pedir_codigo else "No"}.items():
            c.execute(update(db.parametros).where(db.parametros.c.clave == k).values(valor=str(v)))
