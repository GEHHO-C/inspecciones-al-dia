"""Página 2: avance de la semana y lista de inspecciones de la empresa."""
from datetime import timedelta

import streamlit as st

from core import auth, borrador, db, reglas, vista

ss = st.session_state
insp = auth.inspector()
ss.pop("inspeccion_id", None)

st.header(f"Bienvenido, {insp['nombre']}", anchor=False)
st.caption(f"{insp['puesto']} · {insp['empresa']}")
if ss.get("aviso"):
    st.warning(ss.pop("aviso"))


@st.fragment(run_every=30)
def inspecciones():
    """Se vuelve a consultar cada 30 segundos, para ver lo que hacen los compañeros sin recargar la página."""
    hoy = db.hoy()
    ini, fin = reglas.limites_semana(hoy)
    lista = reglas.inspecciones_semana(insp["empresa_id"], hoy)
    st.markdown(f"**Avance de tu empresa** · Semana del {ini:%d/%m} al {fin - timedelta(days=1):%d/%m}")
    vista.avance(reglas.resumen(lista))
    if lista.empty:
        st.info("Tu empresa no tiene inspecciones programadas esta semana.")
    for f in lista.itertuples():
        tarjeta(f, hoy)


def tarjeta(f, hoy):
    with st.container(border=True, key=f"tarjeta_{f.id}"):
        vista.marca(reglas.etiqueta(f.estado, f.fecha_limite, f.borrador, hoy),
                    reglas.color_etiqueta(f.estado, f.fecha_limite, hoy))
        st.markdown((f"**{vista.ot(f.ot)}**  \n" if vista.ot(f.ot) else "") + f"**{f.codigo}** · {f.equipo}")
        st.caption(vista.datos(f.modelo, f.ubicacion, f.fecha_limite))
        if f.estado == "Realizada":
            st.caption(f"Realizada por {f.envio}")
            return
        if f.borrador and f.inicio:
            st.caption(f"Iniciada por {f.inicio}")
        if st.button("Continuar" if f.borrador else "Iniciar", key=f"abrir_{f.id}", type="primary", width="stretch"):
            try:
                borrador.iniciar(f.id, insp["id"])
            except (borrador.NoDisponible, borrador.Incompleta) as e:
                st.error(str(e))
            else:
                ss["inspeccion_id"] = f.id
                st.switch_page("paginas/checklist.py")


inspecciones()
if st.button("Salir", icon=":material/logout:", width="stretch"):
    auth.salir()
