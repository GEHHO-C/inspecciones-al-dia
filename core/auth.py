"""Ingreso del inspector (solo DNI) y del administrador (correo y clave, guardada solo como huella PBKDF2)."""
import hashlib
import hmac
import os
import re
from datetime import timedelta

import streamlit as st
from sqlalchemy import func, insert, select, update

from core import db

ITER = 120_000
MAX_INTENTOS = 5           # fallidos seguidos con el mismo DNI o correo
MAX_FALLIDOS_TOTAL = 30    # fallidos de todos los DNI juntos
BLOQUEO = timedelta(minutes=15)

DNI_LARGO = "El DNI debe tener 8 dígitos."
DNI_NO_REGISTRADO = "DNI no registrado. Comunícate con tu administrador."
CODIGO_NO_COINCIDE = "El DNI o el código de empresa no están registrados. Comunícate con tu administrador."
DEMASIADOS = "Demasiados intentos. Vuelve a intentarlo en 15 minutos."
ADMINISTRADOR, CONSULTA = "Administrador", "Consulta"
CLAVE_INCORRECTA = "Correo o clave incorrectos, o el usuario no está activo."


# ---------- huellas ----------
def hash_pin(pin: str) -> str:
    sal = os.urandom(16)
    h = hashlib.pbkdf2_hmac("sha256", pin.encode(), sal, ITER)
    return f"{sal.hex()}${h.hex()}"


def verificar_pin(pin: str, guardado: str) -> bool:
    try:
        sal, h = guardado.split("$")
    except (AttributeError, ValueError):
        return False
    calc = hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(sal), ITER)
    return hmac.compare_digest(calc.hex(), h)


# ---------- inspector ----------
def inspector_activo(c, **filtro):
    """Datos del inspector por id o dni, o None si él o su empresa están inactivos."""
    i, e = db.inspectores, db.empresas
    q = (select(i.c.id, i.c.dni, i.c.nombre, i.c.puesto, i.c.empresa_id, e.c.nombre.label("empresa"), e.c.codigo)
         .join(e, e.c.id == i.c.empresa_id).where(i.c.activo, e.c.activo))
    for k, v in filtro.items():
        q = q.where(i.c[k] == v)
    fila = c.execute(q).mappings().first()
    return dict(fila) if fila else None


def _bloqueado(c, ahora, maximo, dni=None):
    """Bloqueado durante 15 minutos desde el último fallo, si hubo `maximo` fallos en 15 minutos."""
    t = db.ingresos
    q = select(t.c.fecha).where(t.c.exito.is_(False)).order_by(t.c.fecha.desc(), t.c.id.desc()).limit(maximo)
    if dni:
        ultimo_ok = select(func.max(t.c.id)).where(t.c.dni == dni, t.c.exito).scalar_subquery()
        q = q.where(t.c.dni == dni, t.c.id > func.coalesce(ultimo_ok, 0))
    f = c.execute(q).scalars().all()
    return len(f) == maximo and f[0] - f[-1] <= BLOQUEO and ahora - f[0] < BLOQUEO


def ingresar_dni(dni: str, codigo: str = ""):
    """Devuelve (id del inspector, None) o (None, mensaje). Cada intento con 8 dígitos queda en `ingresos`."""
    dni = (dni or "").strip()
    if not re.fullmatch(r"[0-9]{8}", dni):
        return None, DNI_LARGO
    pide_codigo = pedir_codigo()
    with db.engine().begin() as c:
        ahora = db.ahora()
        if _bloqueado(c, ahora, MAX_INTENTOS, dni) or _bloqueado(c, ahora, MAX_FALLIDOS_TOTAL):
            return None, DEMASIADOS
        insp = inspector_activo(c, dni=dni)
        if insp and pide_codigo:
            bueno, dado = (insp["codigo"] or "").strip().upper(), (codigo or "").strip().upper()
            if not bueno or not hmac.compare_digest(bueno.encode(), dado.encode()):
                insp = None
        c.execute(insert(db.ingresos).values(fecha=ahora, dni=dni, exito=bool(insp)))
    if not insp:
        return None, CODIGO_NO_COINCIDE if pide_codigo else DNI_NO_REGISTRADO
    return insp["id"], None


def pedir_codigo() -> bool:
    return db.parametro("pedir_codigo_empresa", "No") == "Sí"


def inspector():
    """Inspector de la sesión; si no hay, o fue desactivado, vuelve a la portada."""
    insp = None
    if st.session_state.get("inspector_id"):
        with db.engine().connect() as c:
            insp = inspector_activo(c, id=st.session_state["inspector_id"])
    if not insp:
        salir()
    return insp


def salir():
    st.session_state.clear()
    st.switch_page("paginas/portada.py")


# ---------- administrador ----------
def ingresar_admin(correo: str, clave: str):
    """Devuelve (id del administrador, None) o (None, mensaje)."""
    a = db.administradores
    with db.engine().begin() as c:
        f = c.execute(select(a).where(a.c.correo == (correo or "").strip().lower()).with_for_update()).mappings().first()
        ahora = db.ahora()
        if f and f["bloqueado_hasta"] and f["bloqueado_hasta"] > ahora:
            return None, DEMASIADOS
        if f and f["activo"] and verificar_pin(clave or "", f["clave_hash"]):
            c.execute(update(a).where(a.c.id == f["id"]).values(intentos=0, bloqueado_hasta=None))
            return f["id"], None
        if f:
            n = (f["intentos"] or 0) + 1
            lleno = n >= MAX_INTENTOS
            c.execute(update(a).where(a.c.id == f["id"]).values(
                intentos=0 if lleno else n, bloqueado_hasta=ahora + BLOQUEO if lleno else None))
        return None, CLAVE_INCORRECTA


def id_sesion():
    return st.session_state.get("admin_id")


def _de_la_sesion(c):
    a = db.administradores
    f = c.execute(select(a).where(a.c.id == id_sesion(), a.c.activo)).mappings().first() if id_sesion() else None
    return dict(f) if f else None


def administrador():
    """Acceso activo de la sesión, sea de administrador o de consulta, o None."""
    with db.engine().connect() as c:
        return _de_la_sesion(c)


def puede_guardar(c) -> bool:
    """La sesión es de un administrador. Se vuelve a leer de la base: pudo cambiar con la página abierta."""
    f = _de_la_sesion(c)
    return bool(f) and f["rol"] == ADMINISTRADOR and not f["clave_temporal"]


def usa_clave_inicial(admin) -> bool:
    """La clave es la de Secrets o una temporal: hay que cambiarla antes de entrar."""
    if admin["clave_temporal"]:
        return True
    inicial = db.secreto("admin", "clave_inicial")
    return bool(inicial) and verificar_pin(str(inicial), admin["clave_hash"])


def cambiar_clave(admin, actual, nueva, repetida):
    """Devuelve el motivo por el que no se cambió, o None si se cambió."""
    if not verificar_pin(actual or "", admin["clave_hash"]):
        return "La clave actual no es correcta."
    if len(nueva or "") < 8 or not re.search(r"[A-Za-z]", nueva) or not re.search(r"\d", nueva):
        return "La clave nueva debe tener 8 caracteres o más, con letras y números."
    if nueva != repetida:
        return "Las claves nuevas no coinciden."
    if nueva == actual:
        return "La clave nueva debe ser distinta de la actual."
    db.ejecutar(update(db.administradores).where(db.administradores.c.id == admin["id"])
                .values(clave_hash=hash_pin(nueva), clave_temporal=False))
    return None
