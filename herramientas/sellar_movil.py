"""Pone en sw.js la huella de los archivos de la app. Hay que ejecutarlo después de cambiar cualquiera de ellos."""
import hashlib
import re
from pathlib import Path

AQUI = Path(__file__).resolve().parent.parent / "movil"
SELLO = re.compile(r'const VERSION = "([^"]*)"')


def huella() -> str:
    h = hashlib.sha256()
    for f in sorted(AQUI.iterdir()):
        if f.suffix in (".html", ".css", ".js", ".json", ".png", ".webp"):
            datos = f.read_bytes()
            h.update(f.name.encode() + b"\0" + (SELLO.sub("", datos.decode()).encode() if f.name == "sw.js" else datos))
    return h.hexdigest()[:12]


def sellada() -> str:
    return SELLO.search((AQUI / "sw.js").read_text(encoding="utf-8")).group(1)


if __name__ == "__main__":
    sw = AQUI / "sw.js"
    sw.write_text(SELLO.sub(f'const VERSION = "{huella()}"', sw.read_text(encoding="utf-8")), encoding="utf-8")
    print("Versión", sellada())
