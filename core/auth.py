"""Claves del administrador: se guardan solo como huella (PBKDF2). El ingreso se agrega en la etapa 3."""
import hashlib
import hmac
import os

ITER = 120_000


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
