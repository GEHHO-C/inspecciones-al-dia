"""Piezas de pantalla que usan varias páginas."""
import re
from datetime import date

import streamlit as st

from core import db

COLOR = {"Verde": "verde", "Amarillo": "amarillo", "Rojo": "rojo", "Sin asignaciones": "gris",
         "Pendiente": "gris", "Vencida": "rojo", "En curso": "azul", "Realizada": "verde"}


def _marca(texto: str) -> str:
    return f'<span class="marca {COLOR[texto]}">{texto}</span>'


def marca(texto: str):
    st.markdown(_marca(texto), unsafe_allow_html=True)


def fondo(archivo: str):
    """Foto a pantalla completa, oscurecida con el azul de Volcan, y el logo grande. Para las páginas de ingreso."""
    with st.container(key="fondo"):
        st.image(str(db.RAIZ / "assets" / archivo), width="stretch")
    st.html("""<style>
[data-testid="stHeader"]{background:none}
[data-testid="stAppViewContainer"]{background:#24303e}
.st-key-fondo{position:fixed;inset:0;z-index:0;pointer-events:none}
.st-key-fondo *{width:100%;height:100%;max-width:none}
.st-key-fondo img{object-fit:cover;object-position:45% 50%;border-radius:0}
.st-key-fondo [data-testid="stElementToolbar"]{display:none}
.st-key-fondo::after{content:"";position:absolute;inset:0;
  background:linear-gradient(rgba(36,48,62,.7),rgba(36,48,62,.55) 45%,rgba(36,48,62,.88))}
[data-testid="stMainBlockContainer"]{padding-top:clamp(4rem,12vh,8rem);max-width:480px}
[data-testid="stMainBlockContainer"]>*>*:not(.st-key-fondo){position:relative;z-index:1}
[data-testid="stForm"]{border:0;box-shadow:0 8px 28px rgba(0,0,0,.35)}
[data-testid="stHeaderLogo"]{display:none}
[data-testid="stHeading"] h1{color:#fff !important}
[data-testid="stPageLink"] a,[data-testid="stPageLink"] a *{color:#fff !important}
</style>""")
    st.image(str(db.RAIZ / "assets" / "logo-blanco.png"), width=230)


def ot(numero) -> str:
    """Texto de la OT; vacío en las inspecciones creadas antes de usar OT."""
    return f"OT {numero}" if isinstance(numero, str) else ""


def datos(modelo, ubicacion, fecha_limite) -> str:
    return " · ".join([modelo, *([ubicacion] if isinstance(ubicacion, str) else []), f"Programada: {fecha(fecha_limite)}"])


def cantidad(n: float) -> str:
    return f"{n:.10g}"


def literal(texto: str) -> str:
    """Texto escrito por alguien, sin que sus símbolos cambien el formato en pantalla."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!|~<>$:])", r"\\\1", texto)


def fecha(iso: str) -> str:
    return f"{date.fromisoformat(iso):%d/%m/%Y}"


def avance(r: dict):
    """Porcentaje, barra, conteo y semáforo."""
    st.markdown(f"""<div class="avance"><div class="pct">{r["pct"]} %</div>
<div class="barra"><i style="width:{r["pct"]}%"></i></div>
<div class="fila"><span>{r["realizadas"]} de {r["total"]} realizadas</span>{_marca(r["semaforo"])}</div></div>""",
                unsafe_allow_html=True)
