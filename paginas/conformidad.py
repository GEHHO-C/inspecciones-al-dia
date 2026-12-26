"""Página 4: confirmación del envío. Solo se llega con la inspección ya guardada."""
import streamlit as st

from core import auth, borrador, db, reglas, vista

ss = st.session_state
insp = auth.inspector()
iid = ss.get("inspeccion_id")
d = borrador.abrir(iid, insp["id"]) if iid else None
if not d or d["estado"] != "Realizada":
    st.switch_page("paginas/bienvenida.py")

st.success("Inspección registrada", icon=":material/check_circle:")
st.markdown(f"**N.º de registro:** {d['id']}  \n" + (f"**OT:** {d['ot']}  \n" if d["ot"] else "") + f"**Equipo:** {d['codigo']} · {d['equipo']}  \n"
            f"**Enviada:** {d['realizada']:%d/%m/%Y a las %H:%M}"
            + (f"  \n**Pedidos de materiales:** {len(d['pedidos'])}" if d["pedidos"] else ""))
st.write(f"Gracias, {insp['nombre']}. Tu inspección quedó registrada correctamente.")

st.markdown(f"**Avance de la semana de {insp['empresa']}**")
vista.avance(reglas.resumen(reglas.inspecciones_semana(insp["empresa_id"], db.hoy())))

if st.button("Volver a las inspecciones", type="primary", width="stretch"):
    st.switch_page("paginas/bienvenida.py")
if st.button("Salir", icon=":material/logout:", width="stretch"):
    auth.salir()
