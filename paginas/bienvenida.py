"""Página 2: avance del mes y lista de inspecciones."""
import streamlit as st

from core import auth, borrador, db, reglas, vista

ss = st.session_state
insp = auth.inspector()
ss.pop("inspeccion_id", None)

st.header(f"Bienvenido, {insp['nombre']}", anchor=False)
st.caption(f"{insp['puesto']} · {insp['empresa']}")

hoy = db.hoy()
lista = reglas.inspecciones_mes(insp["id"], hoy)
vista.avance(reglas.resumen(lista))

if lista.empty:
    st.info("No tienes inspecciones asignadas este mes.")
for f in lista.itertuples():
    etiqueta = reglas.etiqueta(f.estado, f.fecha_limite, f.borrador, hoy)
    with st.container(border=True):
        vista.marca(etiqueta)
        if vista.ot(f.ot):
            st.markdown(f"**{vista.ot(f.ot)}**")
        st.markdown(f"**{f.codigo}** · {f.equipo}")
        st.caption(f"{f.modelo} · Fecha límite: {vista.fecha(f.fecha_limite)}")
        if f.estado == "Pendiente" and st.button("Continuar" if f.borrador else "Iniciar", key=f"abrir_{f.id}",
                                                 type="primary", width="stretch"):
            try:
                borrador.iniciar(f.id, insp["id"])
            except (borrador.NoDisponible, borrador.Incompleta) as e:
                st.error(str(e))
            else:
                ss["inspeccion_id"] = f.id
                st.switch_page("paginas/checklist.py")

if st.button("Salir", icon=":material/logout:", width="stretch"):
    auth.salir()
