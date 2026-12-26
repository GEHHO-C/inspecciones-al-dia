"""Administración: ingreso con correo y clave, y las pestañas de gestión."""
import pandas as pd
import streamlit as st

from core import administrar as adm
from core import accesos, almacen, auth, db, vista

ss = st.session_state
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


def ingreso():
    vista.fondo("fondo-campamento.webp")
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
        st.download_button("Descargar lo actual (sirve de ejemplo)", lambda: adm.excel_tabla(nombre), f"{nombre}.xlsx",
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
OT_COLUMNAS = {"ot": "OT", "equipo": "Equipo", "empresa": "Empresa", "situacion": "Situación",
               "fecha_limite": st.column_config.DateColumn("Fecha", format="DD/MM/YYYY", required=True),
               "unidad": T("Unidad", max_chars=120), "ubicacion": T("Ubicación", max_chars=120)}


# ---------- pestañas ----------
@st.cache_data(max_entries=4, show_spinner="Leyendo el archivo…")
def leer_programa(datos):
    return adm.leer_programa(datos)


def subir_programa(clave):
    """Lo leído del archivo elegido, o None."""
    archivo = st.file_uploader("Archivo Excel del programa", type=["xlsx"], key=f"xl_{clave}_{ss.get('version', 0)}")
    if not archivo:
        return None
    try:
        return leer_programa(archivo.getvalue())
    except adm.ConErrores as e:
        mostrar_errores(e)
        return None


def confirmar_empresas(faltan, clave):
    """Las empresas nuevas se crean solo si se confirma: podrían estar ya en la app con otro nombre."""
    if not faltan:
        return True
    st.warning(f"No están en la app: {', '.join(faltan)}. Si alguna ya está con otro nombre, cámbiaselo antes en "
               "Inspectores y empresas; si no, sus trabajadores no verían estas OT.")
    return st.checkbox("Son empresas nuevas: crearlas", key=f"crear_{clave}_{ss.get('version', 0)}")


def cargar_programa():
    st.caption("Sube tu programa semanal tal como está y elige la semana. Se leen las columnas E.E. Encargada, Equipo, OT, "
               "FECHA, Unidad y Ubicación. Los equipos que falten se agregan desde la hoja DATOS.")
    p = subir_programa("programa")
    if not p:
        return
    if not p["semanas"]:
        st.error("Ninguna hoja tiene las columnas Equipo, OT y FECHA.")
        return
    esta = adm.lunes(db.hoy().isoformat())
    lista = p["semanas"]
    inicial = next((i for i, x in enumerate(lista) if x["inicio"] == esta), len(lista) - 1)
    s = lista[st.selectbox("Semana", range(len(lista)), index=inicial, key=f"hoja_{ss.get('version', 0)}",
                           format_func=lambda i: lista[i]["hoja"] + (
                               f" · {adm.nombre_semana(lista[i]['inicio'])}" if lista[i]["inicio"] else ""))]
    notas = [(s["repetidas"], "Repetidas en la hoja; se usa la última fecha"),
             (s["sin_numero"], "Equipos sin número de OT; no se cargan"),
             (s["ejecutadas"], "Ya figuran como EJECUTADO; no se cargan")]
    st.write(f"**{len(s['filas'])} OT por cargar**" + "".join(
        f"  \n{texto}: {', '.join(cuales)}." for cuales, texto in notas if cuales))
    if not s["filas"]:
        return
    if s["inicio"] and s["inicio"] < esta:
        st.info("Esta semana ya pasó: lo que cargues aparecerá como vencido hasta que se realice.")
    st.dataframe(pd.DataFrame(s["filas"]), hide_index=True, width="stretch", height=250,
                 column_order=["ot", "equipo", "empresa", "fecha_limite", "unidad", "ubicacion"], column_config=OT_COLUMNAS)
    falta = adm.por_agregar(s["filas"], p["maestro"])
    if falta["equipos_sin_datos"]:
        st.error("Estos equipos no están en la app ni en la hoja DATOS: " + ", ".join(falta["equipos_sin_datos"]))
        return
    if falta["equipos"]:
        st.caption(f"Se agregarán {len(falta['equipos'])} equipos desde la hoja DATOS.")
    listo = confirmar_empresas(falta["empresas"], "programa")
    if st.button("Cargar esta semana", type="primary", disabled=not listo):
        try:
            *r, fuera = adm.cargar_semana(s, p["maestro"], admin["correo"], falta["empresas"])
        except adm.ConErrores as e:
            mostrar_errores(e)
            return
        if s["inicio"]:
            ss["semana_ot"] = s["inicio"]
        avisar(resumen_ots(r) + (f"\n\nEstas OT pendientes de la semana ya no están en la hoja: {', '.join(fuera)}. "
                                 "Si se anularon, desmarca Activo en la tabla." if fuera else ""))


def resumen_ots(r):
    nuevas, cambiadas, omitidas = r
    return (f"OT guardadas: {nuevas} nuevas y {cambiadas} modificadas."
            + (f"\n\nNo se cambiaron: {', '.join(omitidas)}." if omitidas else ""))


def ordenes():
    st.caption("Cada OT es la inspección de un equipo. La ven todos los trabajadores de su empresa y comparten el avance.")
    with st.expander("Cargar el programa semanal", icon=":material/upload_file:"):
        cargar_programa()

    esta = adm.lunes(db.hoy().isoformat())
    opciones = sorted({esta, *adm.semanas()}, reverse=True)
    if ss.get("semana_ot") not in [None, *opciones]:
        del ss["semana_ot"]
    ss.setdefault("semana_ot", esta)
    inicio = st.selectbox("Semana que se muestra", [*opciones, None], key="semana_ot",
                          format_func=lambda x: adm.nombre_semana(x) if x else "Todas")
    aviso_faltas(inicio)
    todas = st.toggle("Mostrar también las desactivadas")
    df = adm.tabla_ots(inicio, todas)
    df["fecha_limite"] = pd.to_datetime(df["fecha_limite"])
    codigos = db.leer("SELECT codigo FROM equipos ORDER BY codigo")["codigo"].tolist()
    editado = st.data_editor(
        df, key=f"ed_ots_{inicio}_{todas}_{ss.get('version', 0)}", num_rows="add", hide_index=True, width="stretch",
        column_order=["ot", "equipo", "empresa", "fecha_limite", "situacion", "unidad", "ubicacion", "activo"],
        disabled=["situacion"],
        column_config={**OT_COLUMNAS, "ot": T("OT", required=True, max_chars=20),
                       "equipo": st.column_config.SelectboxColumn("Equipo", options=codigos, required=True),
                       "empresa": st.column_config.SelectboxColumn("Empresa", options=nombres("empresas"),
                                                                   help="Si la dejas vacía, se usa la del equipo"),
                       "activo": st.column_config.CheckboxColumn("Activo", default=True)})
    a, b = st.columns(2)
    if a.button("Guardar cambios", key="guardar_ots", type="primary", width="stretch"):
        filas = [f for f in editado.to_dict("records") if pd.notna(f.get("id")) or adm._texto(f.get("ot"))]
        try:
            avisar(resumen_ots(adm.guardar_ots(filas, admin["correo"])))
        except adm.ConErrores as e:
            mostrar_errores(e)
    b.download_button("Descargar en Excel", lambda: adm.excel_ots(inicio), "ot.xlsx", XLSX, on_click="ignore",
                      width="stretch", disabled=df.empty)
    inspecciones_sin_ot()


def ver_ordenes():
    """Las OT para quien solo consulta."""
    st.caption("Cada OT es la inspección de un equipo. La situación dice quién la está haciendo o quién la envió.")
    esta = adm.lunes(db.hoy().isoformat())
    opciones = sorted({esta, *adm.semanas()}, reverse=True)
    inicio = st.selectbox("Semana que se muestra", [*opciones, None], index=opciones.index(esta),
                          format_func=lambda x: adm.nombre_semana(x) if x else "Todas")
    df = adm.tabla_ots(inicio)
    df["fecha_limite"] = pd.to_datetime(df["fecha_limite"])
    st.dataframe(df, hide_index=True, width="stretch", column_config=OT_COLUMNAS,
                 column_order=["ot", "equipo", "situacion", "fecha_limite", "empresa", "unidad", "ubicacion"])
    st.download_button("Descargar en Excel", lambda: adm.excel_ots(inicio), "ot.xlsx", XLSX, icon=":material/download:",
                       on_click="ignore", disabled=df.empty)


def aviso_faltas(inicio):
    """Lo que impediría hacer las inspecciones de la semana."""
    modelos, empresas = adm.faltas_semana(inicio)
    if modelos:
        st.warning(f"Falta cargar el checklist de estos modelos: {', '.join(modelos)}. Sin él no se pueden iniciar sus OT.")
    if empresas:
        st.warning(f"Estas empresas tienen OT pero ningún trabajador activo: {', '.join(empresas)}.")


def inspecciones_sin_ot():
    df = adm.sin_ot()
    if df.empty:
        return
    st.subheader("Pendientes creadas sin OT", anchor=False)
    df["borrador"] = df["iniciada"].notna()
    df["fecha_limite"] = pd.to_datetime(df["fecha_limite"])
    st.caption("Son anteriores al uso de OT. Los trabajadores de su empresa todavía las ven. "
               "Marca las que quieras quitar; las que tienen borrador no se pueden quitar.")
    sel = st.dataframe(df, hide_index=True, width="stretch", on_select="rerun", selection_mode="multi-row",
                       key=f"pend_{ss.get('version', 0)}",
                       column_order=["inspector", "empresa", "codigo", "equipo", "fecha_limite", "borrador"],
                       column_config={"fecha_limite": st.column_config.DateColumn("Fecha límite", format="DD/MM/YYYY"),
                                      "codigo": "Código", "inspector": "Asignada a", "empresa": "Empresa",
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


def cargar_maestro():
    st.caption("Lee la hoja DATOS de tu programa: EQUIPO, UNIDAD, EMPRESA RESPONSABLE, FLOTA, ZONA, MODELO y OPERATIVIDAD. "
               "Los de BAJA quedan inactivos. El nombre del equipo será su flota. Los modelos que falten se crean, y "
               "después les cargas su checklist.")
    p = subir_programa("maestro")
    if not p:
        return
    filas = p["maestro"]
    if not filas:
        st.error("El archivo no tiene una hoja con las columnas EQUIPO, EMPRESA RESPONSABLE y MODELO.")
        return
    faltan = adm.por_agregar(filas=[{**f, "equipo": f["codigo"]} for f in filas], maestro=filas)["empresas"]
    st.write(f"**{len(filas)} equipos en la hoja DATOS**")
    listo = confirmar_empresas(faltan, "maestro")
    if st.button("Cargar equipos", type="primary", disabled=not listo):
        try:
            nuevas, cambiadas = adm.cargar_maestro(filas, faltan)
            avisar(f"Equipos cargados: {nuevas} nuevos y {cambiadas} modificados.")
        except adm.ConErrores as e:
            mostrar_errores(e)


def equipos():
    with st.expander("Cargar desde el programa semanal", icon=":material/upload_file:"):
        cargar_maestro()
    editor("equipos", {"codigo": T("Código", required=True), "nombre": T("Nombre", required=True),
                       "unidad": T("Unidad"), "ubicacion": T("Ubicación"),
                       "empresa": st.column_config.SelectboxColumn("Empresa", options=nombres("empresas"), required=True),
                       "modelo": st.column_config.SelectboxColumn("Modelo", options=nombres("plantillas"),
                                                                     required=True)})
    desde_excel("equipos", "Columnas: codigo, nombre, unidad (opcional), ubicacion (opcional), empresa, modelo, activo. "
                "Si el código ya existe, se actualiza.")


def checklists():
    st.subheader("Cargar checklist desde Excel", anchor=False)
    modo = st.segmented_control("Para", ["Por modelo", "Para un equipo"], default="Por modelo",
                                required=True)
    un_equipo = modo == "Para un equipo"
    equipo_id = None
    if un_equipo:
        lista = db.leer("SELECT id, codigo, nombre FROM equipos WHERE activo ORDER BY codigo").set_index("id")
        equipo_id = st.selectbox("Equipo", lista.index, index=None, placeholder="Elige un equipo",
                                 format_func=lambda i: "{codigo} · {nombre}".format(**lista.loc[i]))
        st.caption("Columnas: orden (opcional) y descripcion. Se crea un modelo propio para ese equipo, y los demás no cambian.")
    else:
        st.caption("Columnas: modelo, orden (opcional) y descripcion. Los modelos que no existan se crean.")
    st.caption("El archivo reemplaza el checklist completo: las tareas que no estén en él se desactivan. "
               "Las inspecciones ya iniciadas no cambian.")
    st.download_button("Descargar Excel de ejemplo", adm.modelo_checklist(un_equipo), "checklist.xlsx", XLSX, on_click="ignore")
    archivo = st.file_uploader("Archivo Excel", type=["xlsx"], key=f"xl_check_{ss.get('version', 0)}")
    if archivo and st.button("Cargar checklist", type="primary", disabled=un_equipo and not equipo_id):
        try:
            hechas, n = adm.cargar_checklist(archivo, int(equipo_id) if equipo_id else None)
            avisar(f"Checklist cargado: {n} tareas en {', '.join(hechas)}.")
        except adm.ConErrores as e:
            mostrar_errores(e)

    st.subheader("Modelos", anchor=False)
    editor("plantillas", {"nombre": T("Nombre", required=True), "tipo_equipo": T("Tipo de equipo")})
    st.subheader("Tareas", anchor=False)
    editor("tareas", {"modelo": st.column_config.SelectboxColumn("Modelo", options=nombres("plantillas"),
                                                                    required=True),
                      "orden": st.column_config.NumberColumn("Orden", min_value=1, step=1, required=True),
                      "descripcion": T("Descripción", required=True, width="large")})


MOTIVOS = {"Repetido": "Otra persona ya había enviado esta OT.",
           "No disponible": "La OT cambió de equipo o de empresa, o se anuló, antes de que el celular tuviera internet.",
           "Borrador": "Estaba en curso con internet cuando un celular envió la inspección terminada de la misma OT."}


def por_revisar():
    """Registros de los celulares que no reemplazaron nada y esperan que alguien los vea."""
    df = adm.por_revisar()
    if df.empty:
        return
    with st.expander(f"Registros de celulares por revisar ({len(df)})", icon=":material/rule:"):
        st.caption("No cuentan en el avance ni en los resultados. Compáralos con la inspección registrada de su OT.")
        f = df.iloc[st.selectbox("Registro", range(len(df)), key="por_revisar", format_func=lambda i: " · ".join(
            filter(None, [vista.ot(df["contenido"][i].get("ot")), df["contenido"][i].get("codigo"), df["inspector"][i],
                          f"{df['recibido'][i]:%d/%m/%Y %H:%M}"])))]
        d = f["contenido"]
        st.info(MOTIVOS.get(f["estado"], f["estado"]))
        medidas = [f"{t}: {d[k]:g}" for k, t in (("horometro", "Horómetro (h)"), ("kilometraje", "Kilometraje (km)"))
                   if d.get(k) is not None]
        if medidas:
            st.caption(" · ".join(medidas))
        st.dataframe(pd.DataFrame(d["tareas"]), hide_index=True, width="stretch",
                     column_order=["orden", "descripcion", "resultado", "comentario"],
                     column_config={"orden": "Orden", "descripcion": "Tarea", "resultado": "Resultado", "comentario": "Comentario"})
        if d["pedidos"]:
            st.dataframe(pd.DataFrame(d["pedidos"]), hide_index=True, width="stretch",
                         column_order=["codigo", "material", "cantidad"], column_config=PEDIDO_COLUMNAS)
        de = {t["tarea_id"]: t["descripcion"] for t in d["tareas"]}
        for x in d["fotos"]:
            titulo = f"Disconforme: {de.get(x['tarea_id'], '')}" if x["tarea_id"] else "Foto de prueba"
            imagen = almacen.mostrar(x["ruta"])
            if imagen:
                st.image(imagen, caption=titulo, width=480)
            else:
                st.warning(f"No se pudo mostrar: {titulo}")
        if admin["rol"] == auth.ADMINISTRADOR and st.button("Marcar como revisado"):
            adm.marcar_revisado(f["id"])
            avisar("Registro marcado como revisado.")


def resultados():
    por_revisar()
    df = adm.realizadas()
    if df.empty:
        st.info("Todavía no hay inspecciones realizadas.")
        return
    buscada = st.text_input("Buscar OT", placeholder="Número o parte de él").strip()
    if buscada:
        df = df[df["ot"].fillna("").str.contains(buscada, regex=False)]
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
                       column_order=["id", "ot", "realizada", "codigo", "inspector", "empresa", "resultado", "disconformes"],
                       column_config={"id": "N.º", "ot": "OT", "codigo": "Equipo", "inspector": "Enviada por", "empresa": "Empresa",
                                      "realizada": st.column_config.DatetimeColumn("Enviada", format="DD/MM/YYYY HH:mm"),
                                      "resultado": "Resultado", "disconformes": "Disconformes"}).selection.rows
    if not sel or sel[0] >= len(df):
        return
    f = df.iloc[sel[0]]
    tareas, evidencias = adm.detalle(f["id"])
    st.subheader(f"N.º {f['id']} · {f['codigo']} · {f['equipo']}", anchor=False)
    medidas = [f"{titulo}: {f[c]:g}" for c, titulo in (("horometro", "Horómetro (h)"), ("kilometraje", "Kilometraje (km)"))
               if pd.notna(f[c])]
    quien = [f"Enviada por {f['inspector']}"]
    if f["iniciada_por"] and f["iniciada_por"] != f["inspector"]:
        quien.insert(0, f"Iniciada por {f['iniciada_por']}")
    st.caption(" · ".join([*filter(None, [vista.ot(f["ot"])]), *quien, f"Programada: {vista.fecha(f['fecha_limite'])}",
                           *medidas]))
    st.dataframe(tareas, hide_index=True, width="stretch",
                 column_order=["orden", "descripcion", "resultado", "comentario"],
                 column_config={"orden": "Orden", "descripcion": "Tarea", "resultado": "Resultado",
                                "comentario": "Comentario"})
    suyos = adm.pedidos(f["id"])
    if len(suyos):
        st.markdown("**Pedidos de materiales**")
        st.dataframe(suyos, hide_index=True, width="stretch", column_order=["codigo", "material", "cantidad", "pedido_por"],
                     column_config=PEDIDO_COLUMNAS)
    de = tareas.set_index("tarea_id")["descripcion"]
    for e in evidencias.itertuples():
        imagen = almacen.mostrar(e.ruta)
        titulo = "Foto de prueba" if pd.isna(e.tarea_id) else f"Disconforme: {de[int(e.tarea_id)]}"
        if imagen:
            st.image(imagen, caption=titulo, width=480)
        else:
            st.warning(f"No se pudo mostrar: {titulo}")


PEDIDO_COLUMNAS = {**adm.PEDIDOS, "cantidad": st.column_config.NumberColumn("Cantidad", format="%g"),
                   "creado": st.column_config.DatetimeColumn("Fecha", format="DD/MM/YYYY HH:mm")}


def pedidos():
    df = adm.pedidos()
    if df.empty:
        st.info("Todavía no hay pedidos. Los trabajadores los agregan al llenar el checklist.")
        return
    buscado = st.text_input("Buscar material, código u OT").strip()
    if buscado:
        df = df[df[["material", "codigo", "ot"]].fillna("").apply(
            lambda c: c.str.contains(buscado, case=False, regex=False)).any(axis=1)]
    df["mes"] = df["creado"].dt.strftime("%Y-%m")
    columnas = st.columns(2)
    for n, (col, titulo) in enumerate((("empresa", "Empresa"), ("equipo", "Equipo"), ("mes", "Mes"),
                                       ("inspeccion", "Inspección"))):
        v = columnas[n % 2].selectbox(titulo, ["Todos", *sorted(df[col].unique(), reverse=col == "mes")],
                                      key=f"pedidos_{col}")
        if v != "Todos":
            df = df[df[col] == v]
    st.caption(f"{len(df)} pedidos. «En curso» significa que la inspección todavía no se envía, y el pedido puede cambiar.")
    st.download_button("Descargar en Excel", lambda: adm.excel_pedidos(df), f"pedidos_{db.hoy()}.xlsx", XLSX,
                       icon=":material/download:", on_click="ignore", disabled=df.empty)
    st.dataframe(df, hide_index=True, width="stretch", column_order=list(adm.PEDIDOS), column_config=PEDIDO_COLUMNAS)


def con_accesos():
    st.caption("**Administrador** puede ver y cambiar todo. **Consulta** solo ve y descarga las OT, los resultados y los "
               "pedidos. Los inspectores no van aquí: ingresan con su DNI.")
    if ss.get("clave_creada"):
        nombre, correo, clave = ss["clave_creada"]
        with st.container(border=True, key="tarjeta_clave"):
            st.markdown(f"**Clave temporal de {vista.literal(nombre)}**")
            st.write("Pásale estos datos en privado. La clave no se volverá a mostrar y tendrá que cambiarla al ingresar.")
            st.code(f"Correo: {correo}\nClave: {clave}", language=None)
            if st.button("Ya la copié"):
                del ss["clave_creada"]
                st.rerun()
    df = accesos.lista()
    st.dataframe(df, hide_index=True, width="stretch", column_order=["nombre", "correo", "rol", "activo", "pendiente"],
                 column_config={"nombre": "Nombre", "correo": "Correo", "rol": "Tipo", "activo": "Activo",
                                "pendiente": st.column_config.CheckboxColumn("Falta cambiar su clave")})
    version = ss.get("version", 0)
    st.subheader("Agregar acceso", anchor=False)
    with st.form(f"agregar_acceso_{version}"):
        nombre = st.text_input("Nombre", max_chars=120)
        correo = st.text_input("Correo", max_chars=120, autocomplete="off")
        rol = st.radio("Tipo", accesos.ROLES, index=1, horizontal=True)
        if st.form_submit_button("Agregar", type="primary"):
            con_clave(lambda: accesos.agregar(nombre, correo, rol), nombre.strip(), correo.strip().lower())
    st.subheader("Cambiar un acceso", anchor=False)
    df = df.set_index("id")
    i = st.selectbox("Persona", df.index, index=None, placeholder="Elige a quién cambiar", key=f"acceso_{version}",
                     format_func=lambda i: "{nombre} · {correo}".format(**df.loc[i]))
    if i is None:
        return
    f = df.loc[i]
    rol = st.radio("Tipo", accesos.ROLES, index=accesos.ROLES.index(f["rol"]) if f["rol"] in accesos.ROLES else 1,
                   horizontal=True, key=f"rol_{i}_{version}")
    activo = st.toggle("Activo", bool(f["activo"]), key=f"activo_{i}_{version}", help="Desactívalo para que ya no pueda entrar")
    a, b = st.columns(2)
    if a.button("Guardar cambios", key="guardar_acceso", type="primary", width="stretch"):
        try:
            accesos.cambiar(i, rol, activo)
            avisar(f"Acceso de {f['nombre']} guardado.")
        except adm.ConErrores as e:
            mostrar_errores(e)
    if i != admin["id"] and b.button("Darle una clave temporal nueva", width="stretch"):
        con_clave(lambda: accesos.renovar_clave(i), f["nombre"], f["correo"])


def con_clave(accion, nombre, correo):
    """Ejecuta algo que crea una clave temporal y la deja en pantalla."""
    try:
        ss["clave_creada"] = (nombre, correo, accion())
    except adm.ConErrores as e:
        mostrar_errores(e)
    else:
        avisar(f"Acceso de {nombre} listo. Copia su clave temporal.")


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
consulta = admin["rol"] != auth.ADMINISTRADOR
izq.title("Consulta" if consulta else "Administración", anchor=False)
if der.button("Salir", icon=":material/logout:", width="stretch"):
    auth.salir()
if auth.usa_clave_inicial(admin):
    st.warning("Antes de continuar, cambia la clave que te dieron por una tuya.")
    form_clave()
    st.stop()
with st.container():  # siempre presente: si apareciera y desapareciera, los desplegables de abajo se cerrarían
    if ss.get("hecho"):
        st.success(ss.pop("hecho"))

PESTANAS = {"OT de la semana": ordenes, "Inspectores y empresas": personas, "Equipos": equipos,
            "Modelos y checklists": checklists, "Resultados": resultados, "Pedidos": pedidos,
            "Accesos": con_accesos, "Parámetros": parametros}
if consulta:
    PESTANAS = {"OT de la semana": ver_ordenes, "Resultados": resultados, "Pedidos": pedidos, "Mi clave": form_clave}
for pestana, contenido in zip(st.tabs(list(PESTANAS), key="pestana", on_change="rerun"), PESTANAS.values()):
    if pestana.open:  # solo se consulta la pestaña que se ve
        with pestana:
            contenido()
