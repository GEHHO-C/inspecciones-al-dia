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

st.set_page_config(page_title="Inspecciones al día", page_icon="✅", layout="centered",
                   initial_sidebar_state="collapsed")
st.markdown("""<style>
[data-testid="stMainBlockContainer"]{padding-top:2.5rem;padding-bottom:4rem}
.stButton button,.stFormSubmitButton button,.stDownloadButton button{min-height:48px}
[data-testid="stButtonGroup"] button{min-height:44px}
h1{font-size:clamp(1.9rem,7vw,2.75rem) !important}
.pct{font-size:3.4rem;font-weight:700;line-height:1.1}
.marca{display:inline-block;font-size:.85rem;font-weight:600;padding:3px 12px;border-radius:999px}
.verde{background:#d3ecd9;color:#1d5c34}.amarillo{background:#fbe9b7;color:#6b4a00}
.rojo{background:#f8d4d0;color:#8a1f14}.gris{background:#e1e4df;color:#4a534d}.azul{background:#d5e4f5;color:#1c4a7c}
</style>""", unsafe_allow_html=True)

db.engine()  # crea o pone al día las tablas

pagina = st.navigation([
    st.Page("paginas/portada.py", title="Inspecciones al día", default=True),
    st.Page("paginas/bienvenida.py", title="Mis inspecciones", url_path="bienvenida"),
    st.Page("paginas/checklist.py", title="Checklist", url_path="checklist"),
    st.Page("paginas/conformidad.py", title="Inspección registrada", url_path="conformidad"),
    st.Page("paginas/administracion.py", title="Administración", url_path="administracion"),
], position="hidden")
pagina.run()
