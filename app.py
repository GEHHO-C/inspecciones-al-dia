"""Inspecciones al día: inspecciones de equipos desde el celular."""
import sys
from pathlib import Path

import streamlit as st


def recargar_core():
    """Si la app se actualiza sin nadie conectado, el servidor lee las páginas nuevas pero conserva en memoria el core
    anterior. Al cambiar algún archivo de core se descarta todo, para que se vuelva a importar sin reiniciar."""
    sello = tuple((f.name, f.stat().st_mtime_ns, f.stat().st_size)
                  for f in sorted((Path(__file__).parent / "core").glob("*.py")))
    if getattr(sys.modules.get("core"), "SELLO", None) != sello:
        for m in [m for m in sys.modules if m == "core" or m.startswith("core.")]:
            sys.modules.pop(m, None)
        import core
        core.SELLO = sello


recargar_core()
from core import db  # noqa: E402

st.set_page_config(page_title="Inspecciones al día", page_icon=str(db.RAIZ / "assets" / "icono.png"), layout="centered",
                   initial_sidebar_state="collapsed")
st.html(db.RAIZ / "assets" / "estilo.css")

db.engine()  # crea o pone al día las tablas

pagina = st.navigation([
    st.Page("paginas/portada.py", title="Inspecciones al día", default=True),
    st.Page("paginas/bienvenida.py", title="Mis inspecciones", url_path="bienvenida"),
    st.Page("paginas/checklist.py", title="Checklist", url_path="checklist"),
    st.Page("paginas/conformidad.py", title="Inspección registrada", url_path="conformidad"),
    st.Page("paginas/administracion.py", title="Administración", url_path="administracion"),
], position="hidden")
if pagina.url_path:  # la portada lleva el logo grande
    st.logo(str(db.RAIZ / "assets" / "logo-blanco.png"), size="large")
pagina.run()
