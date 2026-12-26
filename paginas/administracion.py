"""Administración: ingreso con correo y clave, y las pestañas de gestión."""
import pandas as pd
import streamlit as st

from core import administrar as adm
from core import almacen, auth, db, vista

ss = st.session_state
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def ingreso():
    st.title("Administración", anchor=False)
    with st.form("admin"):
        correo = st.text_input("Correo")
        clave = st.text_input("Clave", type="password")
        if st.form_submit_button("Ingresar", type="primary", width="stretch"):
            admin_id, mensaje = auth.ingresar_admin(correo, clave)
            if admin_id:
                ss.clear()
                ss["admin_id"] = admin_id
                st.rerun()
            st.error(mensaje)
    st.page_link("paginas/portada.py", label="Volver a la portada", icon=":material/arrow_back:")


def form_clave():
    with st.form("clave", clear_on_submit=True):
        actual = st.text_input("Clave actual", type="password")
        nueva = st.text_input("Clave nueva", type="password", help="8 caracteres o más, con letras y números")
        repetida = st.text_input("Repite la clave nueva", type="password")
        if st.form_submit_button("Cambiar clave", type="primary"):
            motivo = auth.cambiar_clave(admin, actual, nueva, repetida)
            if motivo:
                st.error(motivo)
            else:
                avisar("Clave cambiada.")


def avisar(texto):
    """Mensaje que se ve después de recargar, con las tablas ya actualizadas."""
    ss["hecho"] = texto
    ss["version"] = ss.get("version", 0) + 1  # editores y cargadores nuevos, sin lo ya guardado
    st.rerun()


def mostrar_errores(e):
    st.error("No se guardó nada. Corrige lo siguiente:\n" + "\n".join(f"- {x}" for x in e.lista[:20])
             + (f"\n- … y {len(e.lista) - 20} más" if len(e.lista) > 20 else ""))


def editor(nombre, columnas):
    """Tabla editable con su botón Guardar. Se pueden agregar filas y pegar celdas desde Excel."""
    df = adm.tabla(nombre)
    df["activo"] = df["activo"].astype(bool)
    editado = st.data_editor(df, key=f"ed_{nombre}_{ss.get('version', 0)}", num_rows="add", hide_index=True,
                             width="stretch", column_order=[c for c in df.columns if c != "id"],
                             column_config={**columnas,
                                            "activo": st.column_config.CheckboxColumn("Activo", default=True)})
    if st.button("Guardar cambios", key=f"guardar_{nombre}", type="primary"):
        campos = adm.TABLAS[nombre]["cols"]
        filas = [f for f in editado.to_dict("records") if not pd.isna(f.get("id")) or
                 any(adm._texto(f.get(c)) for c in campos)]
        try:
            nuevas, cambiadas = adm.guardar(nombre, filas)
            avisar(f"Guardado: {nuevas} nuevas y {cambiadas} modificadas.")
        except adm.ConErrores as e:
            mostrar_errores(e)


def desde_excel(nombre, ayuda):
    with st.expander("Cargar desde Excel", icon=":material/upload_file:"):
        st.caption(ayuda)
        st.download_button("Descargar lo actual (sirve de modelo)", lambda: adm.excel_tabla(nombre), f"{nombre}.xlsx",
                           XLSX, key=f"modelo_{nombre}", on_click="ignore")
        archivo = st.file_uploader("Archivo Excel", type=["xlsx"], key=f"xl_{nombre}_{ss.get('version', 0)}")
        if archivo and st.button("Cargar", key=f"cargar_{nombre}", type="primary"):
            try:
                nuevas, cambiadas = adm.cargar_excel(nombre, archivo)
                avisar(f"Cargado: {nuevas} nuevas y {cambiadas} modificadas.")
            except adm.ConErrores as e:
                mostrar_errores(e)


def nombres(tabla):
    return db.leer(f"SELECT nombre FROM {tabla} ORDER BY nombre")["nombre"].tolist()


T = st.column_config.TextColumn


# ---------- pestañas ----------
def asignaciones():
    inspectores = db.leer("""SELECT i.id, i.nombre, i.dni, i.empresa_id, e.nombre AS empresa FROM inspectores i
        JOIN empresas e ON e.id = i.empresa_id WHERE i.activo AND e.activo ORDER BY i.nombre""").set_index("id")
    if inspectores.empty:
        st.info("Primero registra inspectores y equipos.")
    else:
        quien = st.selectbox("Inspector", inspectores.index, index=None, placeholder="Elige un inspector",
                             format_func=lambda i: "{nombre} · {dni} · {empresa}".format(**inspectores.loc[i]))
        todos = st.toggle("Mostrar equipos de otras empresas")
        equipos = db.leer("SELECT id, codigo, nombre, empresa_id FROM equipos WHERE activo ORDER BY codigo").set_index("id")
        if quien and not todos:
            equipos = equipos[equipos["empresa_id"] == inspectores.loc[quien, "empresa_id"]]
        cuales = st.multiselect("Equipos", equipos.index if quien else [], disabled=not quien,
                                format_func=lambda i: "{codigo} · {nombre}".format(**equipos.loc[i]),
                                placeholder="Elige uno o varios")
        limite = st.date_input("Fecha límite", value=None, min_value=db.hoy(), format="DD/MM/YYYY")
        if st.button("Asignar", type="primary", disabled=not (quien and cuales and limite)):
            creadas, ya = adm.asignar(int(quien), [int(x) for x in cuales], limite, admin["correo"])
            texto = f"Inspecciones creadas: {creadas}."
            if ya:
                texto += " Ya estaban asignadas para esa fecha: " + ", ".join(equipos.loc[sorted(ya), "codigo"]) + "."
            avisar(texto)

    st.subheader("Pendientes", anchor=False)
    df = adm.asignaciones()
    if df.empty:
        st.caption("No hay inspecciones pendientes.")
        return
    df["borrador"] = df["iniciada"].notna()
    df["fecha_limite"] = pd.to_datetime(df["fecha_limite"])
    st.caption("Marca las que quieras quitar. Las que ya tienen borrador no se pueden quitar.")
    sel = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
                       key=f"pend_{ss.get('version', 0)}",
                       column_order=["inspector", "empresa", "codigo", "equipo", "fecha_limite", "borrador"],
                       column_config={"fecha_limite": st.column_config.DateColumn("Fecha límite", format="DD/MM/YYYY"),
                                      "codigo": "Código", "inspector": "Inspector", "empresa": "Empresa",
                                      "equipo": "Equipo", "borrador": "Con borrador"}).selection.rows
    if sel and st.button(f"Quitar {len(sel)} seleccionadas"):
        n = adm.quitar(df.iloc[sel]["id"])
        avisar(f"Quitadas: {n}." + (f" {len(sel) - n} no se quitaron porque tienen borrador." if n < len(sel) else ""))


def personas():
    st.caption("Para dar de baja, desmarca Activo. Puedes pegar celdas copiadas desde Excel.")
    st.subheader("Empresas", anchor=False)
    editor("empresas", {"nombre": T("Nombre", required=True), "ruc": T("RUC", max_chars=11),
                        "codigo": T("Código", help="Solo se usa si activas el código de empresa")})
    desde_excel("empresas", "Columnas: nombre, ruc, codigo, activo.")
    st.subheader("Inspectores", anchor=False)
    editor("inspectores", {"dni": T("DNI", required=True, max_chars=8, validate=r"^[0-9]{8}$"),
                           "nombre": T("Nombre", required=True), "puesto": T("Puesto", required=True),
                           "empresa": st.column_config.SelectboxColumn("Empresa", options=nombres("empresas"),
                                                                       required=True)})
    desde_excel("inspectores", "Columnas: dni, nombre, puesto, empresa, activo. Si el DNI ya existe, se actualiza.")


def equipos():
    editor("equipos", {"codigo": T("Código", required=True), "nombre": T("Nombre", required=True),
                       "unidad": T("Unidad"), "ubicacion": T("Ubicación"),
                       "empresa": st.column_config.SelectboxColumn("Empresa", options=nombres("empresas"), required=True),
                       "plantilla": st.column_config.SelectboxColumn("Plantilla", options=nombres("plantillas"),
                                                                     required=True)})
    desde_excel("equipos", "Columnas: codigo, nombre, unidad (opcional), ubicacion (opcional), empresa, plantilla, activo. "
                "Si el código ya existe, se actualiza.")


def checklists():
    st.subheader("Cargar checklist desde Excel", anchor=False)
    modo = st.segmented_control("Para", ["Por tipo de equipo", "Para un equipo"], default="Por tipo de equipo",
                                required=True)
    un_equipo = modo == "Para un equipo"
    equipo_id = None
    if un_equipo:
        lista = db.leer("SELECT id, codigo, nombre FROM equipos WHERE activo ORDER BY codigo").set_index("id")
        equipo_id = st.selectbox("Equipo", lista.index, index=None, placeholder="Elige un equipo",
                                 format_func=lambda i: "{codigo} · {nombre}".format(**lista.loc[i]))
        st.caption("Columnas: orden (opcional) y descripcion. El equipo tendrá su propia plantilla, y los demás no cambian.")
    else:
        st.caption("Columnas: plantilla, orden (opcional) y descripcion. Las plantillas que no existan se crean.")
    st.caption("El archivo reemplaza el checklist completo: las tareas que no estén en él se desactivan. "
               "Las inspecciones ya iniciadas no cambian.")
    st.download_button("Descargar modelo", adm.modelo_checklist(un_equipo), "checklist.xlsx", XLSX, on_click="ignore")
    archivo = st.file_uploader("Archivo Excel", type=["xlsx"], key=f"xl_check_{ss.get('version', 0)}")
    if archivo and st.button("Cargar checklist", type="primary", disabled=un_equipo and not equipo_id):
        try:
            hechas, n = adm.cargar_checklist(archivo, int(equipo_id) if equipo_id else None)
            avisar(f"Checklist cargado: {n} tareas en {', '.join(hechas)}.")
        except adm.ConErrores as e:
            mostrar_errores(e)

    st.subheader("Plantillas", anchor=False)
    editor("plantillas", {"nombre": T("Nombre", required=True), "tipo_equipo": T("Tipo de equipo")})
    st.subheader("Tareas", anchor=False)
    editor("tareas", {"plantilla": st.column_config.SelectboxColumn("Plantilla", options=nombres("plantillas"),
                                                                    required=True),
                      "orden": st.column_config.NumberColumn("Orden", min_value=1, step=1, required=True),
                      "descripcion": T("Descripción", required=True, width="large")})


def resultados():
    df = adm.realizadas()
    if df.empty:
        st.info("Todavía no hay inspecciones realizadas.")
        return
    a, b = st.columns(2)
    for col, titulo, donde in (("empresa", "Empresa", a), ("codigo", "Equipo", b), ("mes", "Mes de envío", a),
                               ("resultado", "Resultado", b)):
        opciones = sorted(df[col].unique(), reverse=col == "mes")
        v = donde.selectbox(titulo, ["Todos", *opciones], key=f"filtro_{col}")
        if v != "Todos":
            df = df[df[col] == v]
    st.caption(f"{len(df)} inspecciones. Toca una fila para ver sus respuestas y fotos.")
    st.download_button("Descargar en Excel", lambda: adm.excel_resultados(df), f"resultados_{db.hoy()}.xlsx", XLSX,
                       icon=":material/download:", on_click="ignore", disabled=df.empty)
    sel = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="single-row",
                       column_order=["id", "realizada", "codigo", "inspector", "empresa", "resultado", "disconformes"],
                       column_config={"id": "N.º", "codigo": "Equipo", "inspector": "Inspector", "empresa": "Empresa",
                                      "realizada": st.column_config.DatetimeColumn("Enviada", format="DD/MM/YYYY HH:mm"),
                                      "resultado": "Resultado", "disconformes": "Disconformes"}).selection.rows
    if not sel or sel[0] >= len(df):
        return
    f = df.iloc[sel[0]]
    tareas, evidencias = adm.detalle(f["id"])
    st.subheader(f"N.º {f['id']} · {f['codigo']} · {f['equipo']}", anchor=False)
    medidas = [f"{titulo}: {f[c]:g}" for c, titulo in (("horometro", "Horómetro (h)"), ("kilometraje", "Kilometraje (km)"))
               if pd.notna(f[c])]
    st.caption(" · ".join([f["inspector"], f"Fecha límite: {vista.fecha(f['fecha_limite'])}", *medidas]))
    st.dataframe(tareas, hide_index=True, width="stretch",
                 column_order=["orden", "descripcion", "resultado", "comentario"],
                 column_config={"orden": "Orden", "descripcion": "Tarea", "resultado": "Resultado",
                                "comentario": "Comentario"})
    de = tareas.set_index("tarea_id")["descripcion"]
    for e in evidencias.itertuples():
        imagen = almacen.mostrar(e.ruta)
        titulo = "Foto de prueba" if pd.isna(e.tarea_id) else f"Disconforme: {de[int(e.tarea_id)]}"
        if imagen:
            st.image(imagen, caption=titulo, width=480)
        else:
            st.warning(f"No se pudo mostrar: {titulo}")


def parametros():
    p = db.parametros_todos()
    with st.form("parametros"):
        amarillo = st.number_input("Semáforo amarillo desde (%)", 1, 99, int(p["corte_amarillo"]))
        verde = st.number_input("Semáforo verde desde (%)", 2, 100, int(p["corte_verde"]))
        maximo = st.number_input("Máximo de fotos de prueba", 1, 20, int(p["max_fotos_prueba"]))
        codigo = st.toggle("Pedir código de empresa en la portada", p["pedir_codigo_empresa"] == "Sí")
        if st.form_submit_button("Guardar parámetros", type="primary"):
            try:
                adm.guardar_parametros(amarillo, verde, maximo, codigo)
                avisar("Parámetros guardados.")
            except adm.ConErrores as e:
                mostrar_errores(e)
    if p["pedir_codigo_empresa"] == "Sí":
        sin = [f.nombre for f in adm.tabla("empresas").itertuples() if f.activo and not f.codigo]
        if sin:
            st.warning("Estas empresas no tienen código, y sus inspectores no pueden ingresar: " + ", ".join(sin))
    with st.expander("Cambiar mi clave"):
        form_clave()


# ---------- página ----------
admin = auth.administrador()
if not admin:
    ingreso()
    st.stop()
st.html("<style>[data-testid='stMainBlockContainer']{max-width:1000px}</style>")
izq, der = st.columns([3, 1], vertical_alignment="center")
izq.title("Administración", anchor=False)
if der.button("Salir", icon=":material/logout:", width="stretch"):
    auth.salir()
if auth.usa_clave_inicial(admin):
    st.warning("Antes de continuar, cambia la clave inicial.")
    form_clave()
    st.stop()
with st.container():  # siempre presente: si apareciera y desapareciera, los desplegables de abajo se cerrarían
    if ss.get("hecho"):
        st.success(ss.pop("hecho"))

PESTANAS = {"Asignaciones": asignaciones, "Inspectores y empresas": personas, "Equipos": equipos,
            "Plantillas y tareas": checklists, "Resultados": resultados, "Parámetros": parametros}
for pestana, contenido in zip(st.tabs(list(PESTANAS), key="pestana", on_change="rerun"), PESTANAS.values()):
    if pestana.open:  # solo se consulta la pestaña que se ve
        with pestana:
            contenido()
