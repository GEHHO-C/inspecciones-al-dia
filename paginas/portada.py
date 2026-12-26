"""Página 1: ingreso con DNI."""
import streamlit as st

from core import auth, vista

ss = st.session_state

vista.fondo("fondo-valle.webp")
st.title("Inspecciones al día", anchor=False)

pide_codigo = auth.pedir_codigo()
with st.form("ingreso"):
    dni = st.text_input("DNI", max_chars=8, placeholder="8 dígitos", autocomplete="off")
    codigo = st.text_input("Código de empresa", max_chars=20, autocomplete="off") if pide_codigo else ""
    if st.form_submit_button("Ingresar", type="primary", width="stretch"):
        inspector_id, mensaje = auth.ingresar_dni(dni, codigo)
        if inspector_id:
            ss.clear()
            ss["inspector_id"] = inspector_id
            st.switch_page("paginas/bienvenida.py")
        st.error(mensaje)

st.page_link("paginas/administracion.py", label="Administración", icon=":material/lock:")
