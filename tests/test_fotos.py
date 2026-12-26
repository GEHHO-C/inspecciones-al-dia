import io
from datetime import datetime
from types import SimpleNamespace

import pytest
from PIL import Image

from core import almacen, db, fotos


def foto(orientacion=None, fecha=None, tam=(3000, 2000), formato="JPEG"):
    """Mitad izquierda roja y derecha azul."""
    img = Image.new("RGB", tam, "blue")
    img.paste("red", (0, 0, tam[0] // 2, tam[1]))
    ex = Image.Exif()
    if orientacion:
        ex[0x0112] = orientacion
    if fecha:
        ex.get_ifd(fotos.EXIF_IFD)[fotos.FECHA_ORIGINAL] = fecha
    s = io.BytesIO()
    img.save(s, formato, exif=ex)
    return s.getvalue()


def test_fecha_del_archivo():
    assert fotos.fecha_exif(foto(fecha="2026:12:20 08:15:30")) == datetime(2026, 12, 20, 8, 15, 30)
    assert fotos.fecha_exif(foto()) is None
    assert fotos.fecha_exif(foto(fecha="0000:00:00 00:00:00")) is None
    assert fotos.fecha_exif(b"basura") is None


@pytest.mark.parametrize("formato", ["JPEG", "PNG"])
def test_reduce_a_1600_y_escribe_la_franja(formato):
    img = Image.open(io.BytesIO(fotos.preparar(foto(formato=formato), "CAM-01 | 20/12/2026 08:15 | Cámara")))
    assert img.format == "JPEG" and img.size == (1600, 1067)
    franja = img.crop((0, 1067 - 70, 1600, 1067)).convert("L")
    assert franja.getpixel((1590, 35)) < 30 and franja.getextrema()[1] > 200  # fondo negro y letras blancas


def test_queda_derecha():
    img = Image.open(io.BytesIO(fotos.preparar(foto(orientacion=6), "x")))  # celular en vertical
    assert img.height > img.width
    r, _, b = img.getpixel((img.width // 2, 50))
    assert r > 200 and b < 60  # lo que estaba a la izquierda ahora está arriba
    assert not img.getexif()


def test_texto():
    assert fotos.texto_foto("CAM-01", datetime(2026, 12, 20, 8, 15), "Galería") == "CAM-01 | 20/12/2026 08:15 | Galería"


def test_en_internet_exige_el_bucket(monkeypatch):
    monkeypatch.setattr(db, "secreto", lambda s, c: None)
    monkeypatch.setattr(db, "es_local", lambda: False)
    with pytest.raises(RuntimeError, match="storage"):
        almacen.subir("x.jpg", b"")


def test_usa_el_bucket_con_enlaces_firmados(monkeypatch):
    """Comprueba las llamadas al bucket con uno simulado; no sustituye la prueba en Supabase."""
    llamadas = []
    bucket = SimpleNamespace(upload=lambda *a: llamadas.append(("subir", *a)),
                             create_signed_url=lambda r, s: {"signedURL": f"https://x/{r}?s={s}"},
                             remove=lambda r: llamadas.append(("borrar", r)))
    monkeypatch.setattr(db, "secreto", lambda s, c: "x")
    monkeypatch.setattr(almacen, "_bucket", lambda: bucket)
    almacen._firmado.clear()
    almacen.subir("a.jpg", b"1")
    assert almacen.mostrar("a.jpg") == "https://x/a.jpg?s=3600"
    almacen.borrar(["a.jpg"])
    assert llamadas == [("subir", "a.jpg", b"1", {"content-type": "image/jpeg"}), ("borrar", ["a.jpg"])]
