"""Piezas de pantalla que usan varias páginas."""
import re
from datetime import date

import streamlit as st

COLOR = {"Verde": "verde", "Amarillo": "amarillo", "Rojo": "rojo", "Sin asignaciones": "gris",
         "Pendiente": "gris", "Vencida": "rojo", "En curso": "azul", "Realizada": "verde"}


def marca(texto: str):
    st.markdown(f'<span class="marca {COLOR[texto]}">{texto}</span>', unsafe_allow_html=True)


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
    st.markdown(f'<div class="pct">{r["pct"]} %</div>', unsafe_allow_html=True)
    st.progress(r["pct"] / 100)
    st.write(f"{r['realizadas']} de {r['total']} realizadas")
    marca(r["semaforo"])
