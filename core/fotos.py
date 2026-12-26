"""Fecha, tamaño y texto sobre la foto."""
import io
import unicodedata
from datetime import datetime

from PIL import Image, ImageDraw, ImageFont, ImageOps

EXIF_IFD, FECHA_ORIGINAL = 0x8769, 0x9003
LADO = 1600


class FotoInvalida(Exception):
    """El archivo no se puede abrir como foto."""


def fecha_exif(datos: bytes):
    """Fecha en que se tomó la foto según el archivo, o None si no la trae."""
    try:
        v = Image.open(io.BytesIO(datos)).getexif().get_ifd(EXIF_IFD).get(FECHA_ORIGINAL)
        return datetime.strptime(str(v)[:19], "%Y:%m:%d %H:%M:%S")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


def abrir(datos: bytes) -> Image.Image:
    """Abre, endereza y reduce a 1600 px."""
    try:
        img = Image.open(io.BytesIO(datos))
        img.draft("RGB", (LADO, LADO))  # un JPEG grande se lee ya reducido, para no agotar la memoria
        img = ImageOps.exif_transpose(img).convert("RGB")
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as e:
        raise FotoInvalida("No se pudo abrir la foto. Prueba con otra en formato JPG o PNG.") from e
    img.thumbnail((LADO, LADO))
    return img


def _jpeg(img) -> bytes:
    salida = io.BytesIO()
    img.save(salida, "JPEG", quality=80)
    return salida.getvalue()


def vista_previa(datos: bytes) -> bytes:
    return _jpeg(abrir(datos))


def preparar(datos: bytes, texto: str) -> bytes:
    """Endereza, reduce, escribe el texto abajo y devuelve JPEG (sin los datos ocultos del original)."""
    texto = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()  # la fuente no trae tildes
    img = abrir(datos)
    tam = max(16, img.width // 40)
    dibujo = ImageDraw.Draw(img)
    dibujo.rectangle([0, img.height - 2 * tam, img.width, img.height], fill="black")
    dibujo.text((tam // 2, img.height - 1.6 * tam), texto, fill="white", font=ImageFont.load_default(tam))
    return _jpeg(img)


def texto_foto(codigo: str, fecha: datetime, origen: str) -> str:
    return f"{codigo} | {fecha:%d/%m/%Y %H:%M} | {origen}"
