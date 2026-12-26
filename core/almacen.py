"""Fotos: bucket privado de Supabase Storage en producción, data/fotos/ en local."""
import logging

import streamlit as st

from core import db

LOCAL = db.RAIZ / "data" / "fotos"
CADUCA = 3600  # segundos que dura un enlace firmado


def _en_nube():
    if db.secreto("storage", "url"):
        return True
    if db.es_local():
        return False
    raise RuntimeError("Falta [storage] en Secrets: sin el bucket, las fotos se perderían.")


@st.cache_resource
def _cliente(url, clave):
    from supabase import create_client
    return create_client(url, clave)


def _bucket():
    cliente = _cliente(db.secreto("storage", "url"), db.secreto("storage", "clave"))
    return cliente.storage.from_(db.secreto("storage", "bucket") or "evidencias")


def subir(ruta: str, datos: bytes):
    if _en_nube():
        _bucket().upload(ruta, datos, {"content-type": "image/jpeg"})
        return
    destino = LOCAL / ruta
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_bytes(datos)


@st.cache_data(ttl=CADUCA - 600, show_spinner=False)
def _firmado(ruta: str) -> str:
    return _bucket().create_signed_url(ruta, CADUCA)["signedURL"]


def mostrar(ruta: str):
    """Lo que recibe st.image: un enlace firmado que caduca, o el archivo local. None si no está disponible."""
    try:
        if _en_nube():
            return _firmado(ruta)
        return (LOCAL / ruta).read_bytes()
    except Exception:  # noqa: BLE001 - una foto que no carga no debe impedir usar la página
        logging.exception("No se pudo mostrar %s", ruta)
        return None


def borrar(rutas):
    """Borra los archivos. Si falla, solo queda un archivo sin uso: la base ya no lo menciona."""
    if not rutas:
        return
    try:
        if _en_nube():
            _bucket().remove(list(rutas))
        else:
            for r in rutas:
                (LOCAL / r).unlink(missing_ok=True)
    except Exception:  # noqa: BLE001
        logging.exception("No se pudieron borrar %s", rutas)
