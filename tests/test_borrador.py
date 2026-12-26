import io
import threading
from datetime import timedelta

import pytest
from PIL import Image

from core import almacen, borrador, db, fotos

UNO, DOS = 1, 2  # inspectores


def jpg(ancho=400, alto=300, exif=None):
    s = io.BytesIO()
    Image.new("RGB", (ancho, alto), "white").save(s, "JPEG", **({"exif": exif} if exif else {}))
    return s.getvalue()


@pytest.fixture
def insp(base):
    """Inspección 2 (CAM-01, este mes, inspector uno) ya iniciada, con 3 tareas."""
    borrador.iniciar(2, UNO)
    return 2


def tareas(i):
    return [t["tarea_id"] for t in borrador.abrir(i, UNO)["tareas"]]


def foto(i, tarea=None, quien=UNO):
    borrador.agregar_foto(i, quien, tarea, jpg(), "Cámara", db.ahora())


def completar(i):
    for t in tareas(i):
        borrador.responder(i, UNO, t, "Conforme")
    foto(i)


def archivos(base):
    return [p for p in base.rglob("*.jpg")]


def test_iniciar_copia_solo_tareas_activas_y_continuar_no_cambia_nada(insp):
    d = borrador.abrir(insp, UNO)
    assert [t["orden"] for t in d["tareas"]] == [1, 2, 3] and all(t["resultado"] is None for t in d["tareas"])
    borrador.responder(insp, UNO, d["tareas"][0]["tarea_id"], "Conforme")
    db.ejecutar(db.tareas.update().values(descripcion="cambiada"))
    borrador.iniciar(insp, UNO)
    d2 = borrador.abrir(insp, UNO)
    assert d2["tareas"][0]["resultado"] == "Conforme" and d2["tareas"][0]["descripcion"] != "cambiada"


def test_iniciar_sin_tareas(base):
    db.ejecutar(db.tareas.update().values(activo=False))
    with pytest.raises(borrador.Incompleta):
        borrador.iniciar(2, UNO)
    assert borrador.abrir(2, UNO)["iniciada"] is None


def test_otro_inspector_no_puede_ver_ni_tocar(insp, base):
    t = tareas(insp)[0]
    assert borrador.abrir(insp, DOS) is None
    for accion in (lambda: borrador.iniciar(insp, DOS), lambda: borrador.responder(insp, DOS, t, "Conforme"),
                   lambda: borrador.comentar(insp, DOS, t, "x"), lambda: borrador.guardar_medidas(insp, DOS, 1, 1),
                   lambda: foto(insp, quien=DOS), lambda: borrador.quitar_foto(insp, DOS, 1),
                   lambda: borrador.descartar(insp, DOS), lambda: borrador.enviar(insp, DOS, None, None)):
        with pytest.raises(borrador.NoDisponible):
            accion()
    assert not archivos(base)


def test_disconforme_exige_foto_y_volver_a_conforme_la_borra(insp, base):
    completar(insp)
    t = tareas(insp)[1]
    borrador.responder(insp, UNO, t, "Disconforme")
    assert borrador.faltantes(borrador.abrir(insp, UNO)) == ["Tareas disconformes sin foto: 1"]
    with pytest.raises(borrador.Incompleta):
        borrador.enviar(insp, UNO, None, None)
    foto(insp, t)
    borrador.comentar(insp, UNO, t, " frenos gastados ")
    d = borrador.abrir(insp, UNO)
    assert not borrador.faltantes(d) and d["tareas"][1]["comentario"] == "frenos gastados" and len(archivos(base)) == 2
    borrador.responder(insp, UNO, t, "Conforme")
    d = borrador.abrir(insp, UNO)
    assert d["tareas"][1]["comentario"] is None and len(d["fotos"]) == 1 and len(archivos(base)) == 1
    assert not borrador.faltantes(d)


def test_limites_de_fotos(insp, base):
    t = tareas(insp)[0]
    with pytest.raises(borrador.Incompleta):  # sin marcar Disconforme
        foto(insp, t)
    borrador.responder(insp, UNO, t, "Disconforme")
    foto(insp, t)
    with pytest.raises(borrador.Incompleta):
        foto(insp, t)
    for _ in range(5):
        foto(insp)
    with pytest.raises(borrador.Incompleta):
        foto(insp)
    assert len(archivos(base)) == 6
    borrador.quitar_foto(insp, UNO, borrador.abrir(insp, UNO)["fotos"][-1]["id"])
    assert len(archivos(base)) == 5


def test_foto_futura_o_danada(insp, base):
    with pytest.raises(borrador.Incompleta):
        borrador.agregar_foto(insp, UNO, None, jpg(), "Galería", db.ahora() + timedelta(minutes=5))
    with pytest.raises(fotos.FotoInvalida):
        borrador.agregar_foto(insp, UNO, None, b"no es una foto", "Galería", db.ahora())
    assert not archivos(base)


def test_si_el_almacen_falla_no_queda_la_foto_en_la_base(insp, monkeypatch):
    def falla(*_):
        raise OSError("sin conexión")
    monkeypatch.setattr(almacen, "subir", falla)
    with pytest.raises(OSError):
        foto(insp)
    assert not borrador.abrir(insp, UNO)["fotos"]


def test_enviar_sin_medidas_y_segundo_toque(insp):
    completar(insp)
    assert borrador.enviar(insp, UNO, None, None) is True
    primera = borrador.abrir(insp, UNO)["realizada"]
    assert borrador.enviar(insp, UNO, 5, 5) is False
    d = borrador.abrir(insp, UNO)
    assert d["estado"] == "Realizada" and d["realizada"] == primera and d["horometro"] is None


def test_dos_envios_a_la_vez_registran_uno(insp):
    completar(insp)
    salida, barrera = [], threading.Barrier(4)

    def tocar():
        barrera.wait()
        salida.append(borrador.enviar(insp, UNO, 10, None))
    hilos = [threading.Thread(target=tocar) for _ in range(4)]
    [h.start() for h in hilos]
    [h.join() for h in hilos]
    assert sorted(salida) == [False, False, False, True]


def test_enviar_guarda_medidas_y_el_ultimo_comentario(insp):
    completar(insp)
    t = tareas(insp)[0]
    borrador.responder(insp, UNO, t, "Disconforme")
    foto(insp, t)
    borrador.enviar(insp, UNO, 120.5, 0, {t: "último"})
    d = borrador.abrir(insp, UNO)
    assert (d["horometro"], d["kilometraje"], d["tareas"][0]["comentario"]) == (120.5, 0, "último")


def test_realizada_no_se_edita(insp):
    completar(insp)
    borrador.enviar(insp, UNO, None, None)
    t = tareas(insp)[0]
    for accion in (lambda: borrador.iniciar(insp, UNO), lambda: borrador.responder(insp, UNO, t, "Disconforme"),
                   lambda: foto(insp), lambda: borrador.quitar_foto(insp, UNO, 1),
                   lambda: borrador.guardar_medidas(insp, UNO, 1, 1), lambda: borrador.descartar(insp, UNO)):
        with pytest.raises(borrador.NoDisponible):
            accion()


def test_descartar_borra_todo_y_se_puede_volver_a_iniciar(insp, base):
    completar(insp)
    borrador.guardar_medidas(insp, UNO, 1, 2)
    borrador.descartar(insp, UNO)
    d = borrador.abrir(insp, UNO)
    assert (d["iniciada"], d["horometro"], d["kilometraje"], d["tareas"], d["fotos"]) == (None, None, None, [], [])
    assert not archivos(base)
    borrador.iniciar(insp, UNO)
    assert len(tareas(insp)) == 3
