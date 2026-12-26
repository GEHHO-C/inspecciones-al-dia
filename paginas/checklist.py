"""Página 3: checklist y evidencias. Cada respuesta y cada foto se guarda al momento."""
import logging
from datetime import datetime

import streamlit as st

from core import almacen, auth, borrador, db, fotos, vista

ss = st.session_state
insp = auth.inspector()
iid = ss.get("inspeccion_id")
d = borrador.abrir(iid, insp["id"]) if iid else None
if d and d["estado"] == "Realizada" and ss.get("enviada") == iid:
    st.switch_page("paginas/conformidad.py")
if not d or d["estado"] == "Realizada" or not d["iniciada"]:
    if d:
        ss["aviso"] = (f"{d['envio']} ya envió la inspección de {d['codigo']}." if d["estado"] == "Realizada" else
                       f"El borrador de {d['codigo']} fue descartado.")
    st.switch_page("paginas/bienvenida.py")

FALLO = "No se pudo guardar. Revisa tu conexión y vuelve a intentarlo."


def intentar(accion, *args):
    """Ejecuta una acción que guarda; si falla, deja el mensaje para mostrarlo en la página."""
    try:
        accion(iid, insp["id"], *args)
        return True
    except (borrador.NoDisponible, borrador.Incompleta, fotos.FotoInvalida) as e:
        ss["aviso"] = str(e)
    except Exception:  # noqa: BLE001 - base o almacén sin respuesta: el inspector puede reintentar
        logging.exception("No se pudo guardar la inspección %s", iid)
        ss["aviso"] = FALLO
    return False


def al_dia(k, guardado):
    """Pone en el control lo que hay en la base cuando cambió: el borrador se comparte con los compañeros."""
    if k not in ss or ss.get(f"bd_{k}", guardado) != guardado:
        ss[k] = guardado
    ss[f"bd_{k}"] = guardado


# ---------- acciones de los controles ----------
def al_responder(tarea_id):
    if not intentar(borrador.responder, tarea_id, ss[f"res_{iid}_{tarea_id}"]):
        ss.pop(f"res_{iid}_{tarea_id}", None)  # vuelve a mostrar lo que hay en la base
    elif ss.get("foto_de") == tarea_id:
        cerrar_foto()


def al_comentar(tarea_id):
    if ss.get("enviada") != iid:
        intentar(borrador.comentar, tarea_id, ss[f"com_{iid}_{tarea_id}"])


def al_medir(medida, k):
    if ss.get("enviada") != iid:
        intentar(borrador.guardar_medidas, {medida: ss[k]})


PEDIDO = [f"ped_{campo}_{iid}" for campo in ("codigo", "material", "cantidad")]


def al_pedir():
    if intentar(borrador.agregar_pedido, *(ss.get(k) for k in PEDIDO)):
        for k in PEDIDO:
            ss[k] = None
    else:
        ss["aviso_pedido"] = ss.pop("aviso")


def al_enviar():
    if any(ss.get(k) for k in PEDIDO):
        ss["aviso"] = "Tienes un pedido escrito sin agregar. Pulsa Agregar pedido o borra esos datos."
        return
    ahora = borrador.abrir(iid, insp["id"])  # un compañero pudo guardar algo desde que se mostró la página

    def ultimo(k, guardado):
        return ss[k] if k in ss and ss[k] != ss.get(f"bd_{k}") else guardado
    comentarios = {t["tarea_id"]: ultimo(f"com_{iid}_{t['tarea_id']}", t["comentario"]) for t in ahora["tareas"]}
    if intentar(borrador.enviar, ultimo(f"hor_{iid}", ahora["horometro"]), ultimo(f"km_{iid}", ahora["kilometraje"]),
                comentarios):
        ss["enviada"] = iid
        ss.pop("aviso", None)


def abrir_foto(de):
    cerrar_foto()
    ss["foto_de"] = de


def cerrar_foto():
    ss.pop("foto_de", None)
    ss.pop("foto_recibida", None)
    ss["foto_n"] = ss.get("foto_n", 0) + 1  # controles nuevos: la misma foto no se guarda dos veces


def al_guardar_foto(tarea_id, datos, origen, fecha):
    if intentar(borrador.agregar_foto, tarea_id, datos, origen, fecha):
        cerrar_foto()


# ---------- piezas ----------
def ver_foto(f):
    imagen = almacen.mostrar(f["ruta"])
    if imagen:
        st.image(imagen, width="stretch")
    else:
        st.warning("La foto está guardada, pero no se pudo mostrar ahora.")
    st.button("Quitar foto", key=f"quitar_{f['id']}", icon=":material/delete:", width="stretch",
              on_click=intentar, args=(borrador.quitar_foto, f["id"]))


def pedir_foto(de, tarea_id):
    """Botón Agregar foto y, al pulsarlo, cámara o archivo. Solo hay uno abierto a la vez."""
    if ss.get("foto_de") != de:
        st.button("Agregar foto", key=f"agregar_{de}", icon=":material/add_a_photo:", width="stretch",
                  on_click=abrir_foto, args=(de,))
        return
    n = ss["foto_n"]
    modo = st.segmented_control("Origen de la foto", ["Tomar foto", "Adjuntar foto"], key=f"modo_{n}",
                                label_visibility="collapsed", width="stretch")
    archivo = None
    if modo == "Tomar foto":
        origen, archivo = "Cámara", st.camera_input("Tomar foto", key=f"camara_{n}", label_visibility="collapsed")
        st.caption("Si se abre la cámara frontal, cámbiala en pantalla o usa Adjuntar foto.")
    elif modo == "Adjuntar foto":
        origen, archivo = "Galería", st.file_uploader("JPG o PNG, hasta 20 MB", type=["jpg", "jpeg", "png"],
                                                      max_upload_size=20, key=f"archivo_{n}")
    if archivo:
        if ss.get("foto_recibida", (None,))[0] != archivo.file_id:
            ss["foto_recibida"] = (archivo.file_id, db.ahora())
        datos, recibida = archivo.getvalue(), ss["foto_recibida"][1]
        try:
            if modo == "Adjuntar foto":  # la cámara ya muestra su propia vista previa
                st.image(fotos.vista_previa(datos), caption="Vista previa", width="stretch")
            fecha = recibida if origen == "Cámara" else fecha_adjunta(datos, n)
            st.button("Guardar foto", key=f"guardar_{n}", type="primary", width="stretch", disabled=fecha is None,
                      on_click=al_guardar_foto, args=(tarea_id, datos, origen, fecha))
        except fotos.FotoInvalida as e:
            st.error(str(e))
    st.button("Cancelar", key=f"cancelar_{n}", width="stretch", on_click=cerrar_foto)


def fecha_adjunta(datos, n):
    """Fecha del archivo o, si no la trae, la que indique el inspector. None mientras falte."""
    ahora = db.ahora()
    del_archivo = fotos.fecha_exif(datos)
    if del_archivo and del_archivo <= ahora:
        st.caption(f"Tomada el {del_archivo:%d/%m/%Y a las %H:%M}, según el archivo.")
        return del_archivo
    st.info("La foto no trae su fecha. Indica cuándo se tomó.")
    a, b = st.columns(2)
    dia = a.date_input("Fecha", value=None, max_value=ahora.date(), format="DD/MM/YYYY", key=f"dia_{n}")
    hora = b.time_input("Hora", value=None, step=300, key=f"hora_{n}")
    if not dia or hora is None:
        return None
    fecha = datetime.combine(dia, hora)
    if fecha > ahora:
        st.error("La fecha de la foto no puede ser futura.")
        return None
    return fecha


@st.dialog("Descartar inspección")
def confirmar_descartar():
    st.write("Se borrarán todas las respuestas, fotos y pedidos de este borrador, también las de tus compañeros. "
             "No se puede deshacer.")
    if st.button("Sí, descartar", type="primary", width="stretch"):
        if intentar(borrador.descartar):
            for k in [k for k in ss if str(k).startswith(("res_", "com_", "hor_", "km_", "bd_", "ped_"))]:
                del ss[k]
            cerrar_foto()
            st.switch_page("paginas/bienvenida.py")
        st.error(ss.pop("aviso"))
    if st.button("Cancelar", width="stretch"):
        st.rerun()


# ---------- página ----------
st.header(f"{d['codigo']} · {d['equipo']}", anchor=False)
if vista.ot(d["ot"]):
    st.markdown(f"**{vista.ot(d['ot'])}**")
st.caption(vista.datos(d["modelo"], d["ubicacion"], d["fecha_limite"]))
suya = d["iniciada_por"] == insp["id"]
if not suya and d["inicio"]:
    st.info(f"La inició {d['inicio']}. Lo que respondas se guarda en la misma inspección.")

for i, t in enumerate(d["tareas"], start=1):
    tid = t["tarea_id"]
    with st.container(border=True, key=f"tarjeta_t_{tid}"):
        k = f"res_{iid}_{tid}"
        al_dia(k, t["resultado"])
        st.segmented_control(f"{i}. {t['descripcion']}", ["Conforme", "Disconforme"], key=k, width="stretch",
                             on_change=al_responder, args=(tid,))
        if t["resultado"] == "Disconforme":
            foto = next((f for f in d["fotos"] if f["tarea_id"] == tid), None)
            if foto:
                ver_foto(foto)
            else:
                st.markdown("Foto obligatoria")
                pedir_foto(tid, tid)
            k = f"com_{iid}_{tid}"
            al_dia(k, t["comentario"] or "")
            st.text_area("Comentario (opcional)", key=k, max_chars=500, height=80, on_change=al_comentar, args=(tid,))

al_dia(f"hor_{iid}", d["horometro"])
al_dia(f"km_{iid}", d["kilometraje"])
st.number_input("Horómetro (h), opcional", min_value=0.0, step=1.0, format="%.1f", key=f"hor_{iid}",
                on_change=al_medir, args=("horometro", f"hor_{iid}"))
st.number_input("Kilometraje (km), opcional", min_value=0.0, step=1.0, format="%.1f", key=f"km_{iid}",
                on_change=al_medir, args=("kilometraje", f"km_{iid}"))

prueba = [f for f in d["fotos"] if f["tarea_id"] is None]
maximo = int(db.parametro("max_fotos_prueba", "5"))
st.subheader(f"Fotos de prueba ({len(prueba)} de {maximo})", anchor=False)
st.caption(f"Mínimo 1 y máximo {maximo}.")
for f in prueba:
    with st.container(border=True, key=f"tarjeta_foto_{f['id']}"):
        ver_foto(f)
if len(prueba) < maximo:
    pedir_foto("prueba", None)

st.subheader("Pedidos de materiales (opcional)", anchor=False)
for f in d["pedidos"]:
    with st.container(border=True, key=f"tarjeta_ped_{f['id']}"):
        st.markdown(f"**{vista.cantidad(f['cantidad'])} ×** {vista.literal(f['material'])}")
        st.caption(" · ".join([vista.literal(f["codigo"]) if f["codigo"] else "Sin código", f"Pedido por {f['quien']}"]))
        st.button("Quitar pedido", key=f"quitar_pedido_{f['id']}", icon=":material/delete:", width="stretch",
                  on_click=intentar, args=(borrador.quitar_pedido, f["id"]))
with st.container(border=True, key="tarjeta_pedido"):
    st.text_input("Código SAP / N.º de parte", key=PEDIDO[0], value=None, max_chars=40, placeholder="Si lo conoces")
    st.text_input("Nombre del material", key=PEDIDO[1], value=None, max_chars=150)
    st.number_input("Cantidad", key=PEDIDO[2], value=None, min_value=0.0, step=1.0, format="%g")
    if ss.get("aviso_pedido"):
        st.error(ss.pop("aviso_pedido"))
    st.button("Agregar pedido", icon=":material/add_shopping_cart:", width="stretch", on_click=al_pedir)

falta = borrador.faltantes(d)
if falta:
    st.warning("**Para enviar falta:**\n" + "\n".join(f"- {x}" for x in falta))
if ss.get("aviso"):
    st.error(ss.pop("aviso"))
st.button("Enviar inspección", type="primary", width="stretch", disabled=bool(falta), on_click=al_enviar)
if st.button("Guardar y volver", width="stretch"):
    cerrar_foto()
    st.switch_page("paginas/bienvenida.py")
if suya and st.button("Descartar", icon=":material/delete:", width="stretch"):
    confirmar_descartar()
