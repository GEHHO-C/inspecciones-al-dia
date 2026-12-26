"""Quién entra a Administración: administradores, que pueden todo, y personas de consulta, que solo ven y descargan."""
import re
import secrets

import pandas as pd
from sqlalchemy import func, insert, select, update
from sqlalchemy.exc import IntegrityError

from core import auth, db
from core.administrar import ConErrores, escribir

A = db.administradores
ROLES = [auth.ADMINISTRADOR, auth.CONSULTA]
LETRAS, CIFRAS = "abcdefghjkmnpqrstuvwxyz", "23456789"  # sin las que se confunden al copiarlas


def lista() -> pd.DataFrame:
    df = db.leer(select(A.c.id, A.c.nombre, A.c.correo, A.c.rol, A.c.activo, A.c.clave_temporal).order_by(A.c.nombre, A.c.id))
    df["activo"] = df["activo"].astype(bool)
    df["pendiente"] = df.pop("clave_temporal").eq(True)
    return df


def _clave_temporal() -> str:
    return "".join(secrets.choice(LETRAS) for _ in range(6)) + "".join(secrets.choice(CIFRAS) for _ in range(4))


def agregar(nombre, correo, rol) -> str:
    """Crea el acceso y devuelve su clave temporal, que no se guarda y habrá que cambiar en el primer ingreso."""
    nombre, correo = (nombre or "").strip(), (correo or "").strip().lower()
    errores = [m for falla, m in (
        (not nombre or len(nombre) > 120, "Escribe el nombre."),
        (len(correo) > 120 or not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", correo), "Escribe un correo válido."),
        (rol not in ROLES, "Elige el tipo de acceso.")) if falla]
    if errores:
        raise ConErrores(errores)
    clave = _clave_temporal()
    try:
        with escribir() as c:
            c.execute(insert(A).values(nombre=nombre, correo=correo, rol=rol, clave_hash=auth.hash_pin(clave),
                                       clave_temporal=True, activo=True, intentos=0))
    except IntegrityError as e:
        raise ConErrores([f"{correo} ya tiene un acceso. Búscalo en la lista para cambiarlo."]) from e
    return clave


def cambiar(acceso_id, rol, activo):
    """Cambia el tipo de acceso o lo da de baja. Siempre queda un administrador activo que ya puso su propia clave."""
    if rol not in ROLES:
        raise ConErrores(["Elige el tipo de acceso."])
    with escribir() as c:
        c.execute(select(A.c.id).order_by(A.c.id).with_for_update()).all()  # dos cambios a la vez van uno tras otro
        c.execute(update(A).where(A.c.id == int(acceso_id)).values(rol=rol, activo=bool(activo)))
        quedan = c.execute(select(func.count()).select_from(A).where(
            A.c.activo, A.c.rol == auth.ADMINISTRADOR, func.coalesce(A.c.clave_temporal, False).is_(False))).scalar()
        if not quedan:
            raise ConErrores(["Debe quedar al menos un administrador activo que ya haya ingresado y cambiado su clave."])


def renovar_clave(acceso_id) -> str:
    """Clave temporal nueva para quien olvidó la suya; también quita el bloqueo por intentos fallidos."""
    clave = _clave_temporal()
    with escribir() as c:
        if auth.id_sesion() == int(acceso_id):
            raise ConErrores(["Para cambiar tu propia clave usa Cambiar mi clave."])
        c.execute(update(A).where(A.c.id == int(acceso_id)).values(
            clave_hash=auth.hash_pin(clave), clave_temporal=True, intentos=0, bloqueado_hasta=None))
    return clave
