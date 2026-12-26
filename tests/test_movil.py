"""Servicio de la app del celular (supabase/functions/movil), ejecutado con Deno contra Postgres y un almacén simulado."""
import json
import os
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from sqlalchemy import text

from core import administrar as adm
from core import borrador, db

sys.path.insert(0, str(db.RAIZ / "herramientas"))
import sellar_movil  # noqa: E402

DENO = os.environ.get("DENO") or shutil.which("deno")
JPG = b"\xff\xd8\xff\xe0prueba"


def test_la_version_de_la_app_esta_al_dia():
    assert sellar_movil.sellada() == sellar_movil.huella(), "ejecuta python herramientas/sellar_movil.py"


class Almacen(BaseHTTPRequestHandler):
    fotos, claves = {}, set()

    def do_POST(self):
        cuerpo = self.rfile.read(int(self.headers["content-length"]))
        self.claves.add(self.headers["apikey"])
        resto = self.path.removeprefix("/storage/v1/object/")
        if resto.startswith("list/"):
            carpeta = json.loads(cuerpo)["prefix"] + "/"
            r = [{"name": k.removeprefix(carpeta)} for k in self.fotos if k.startswith(carpeta)]
        else:
            self.fotos[resto.removeprefix("evidencias/")] = cuerpo
            r = {}
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps(r).encode())

    def log_message(self, *a):
        pass


def _puerto():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def servicio():
    pg = os.environ.get("PRUEBA_PG_URL")
    if not DENO or not pg:
        pytest.skip("requiere Deno y PRUEBA_PG_URL")
    almacen, puerto = ThreadingHTTPServer(("127.0.0.1", 0), Almacen), _puerto()
    threading.Thread(target=almacen.serve_forever, daemon=True).start()
    p = subprocess.Popen(
        [DENO, "run", "--node-modules-dir=none", "--allow-net", "--allow-env", str(db.RAIZ / "supabase/functions/movil/index.ts")],
        env={**os.environ, "SUPABASE_DB_URL": pg.replace("+psycopg2", ""), "PUERTO": str(puerto),
             "SUPABASE_URL": f"http://127.0.0.1:{almacen.server_port}", "SUPABASE_SECRET_KEYS": '{"default": "sb_secret_x"}'})
    for _ in range(100):
        try:
            socket.create_connection(("127.0.0.1", puerto), 1).close()
            break
        except OSError:
            time.sleep(.1)
    yield f"http://127.0.0.1:{puerto}/movil"
    p.terminate()
    p.wait()
    almacen.shutdown()


@pytest.fixture
def api(servicio, base, url):
    if not url.startswith("postgresql"):
        pytest.skip("el servicio solo usa Postgres")

    def pedir(accion, cuerpo=None, sesion="", **cabeceras):
        q = urllib.request.Request(f"{servicio}?accion={accion}", method="POST",
                                   data=cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo or {}).encode(),
                                   headers={"x-sesion": sesion, **{k.replace("_", "-"): v for k, v in cabeceras.items()}})
        try:
            with urllib.request.urlopen(q, timeout=20) as r:
                return r.status, json.load(r)
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)
    return pedir


def entrar(api, dni="01234567"):
    e, d = api("ingresar", {"dni": dni})
    assert e == 200, d
    return d["sesion"]


def armar(api, s, ot="90000002", **cambios):
    """Un registro completo para la OT, como lo arma el celular."""
    d = api("datos", sesion=s)[1]
    i = next(x for x in d["inspecciones"] if x["ot"] == ot)
    r = {"envio": str(uuid.uuid4()), "inspeccion_id": i["id"], "equipo_id": i["equipo_id"], "ot": ot, "codigo": i["codigo"],
         "iniciada": f"{db.ahora():%Y-%m-%dT%H:%M:%S}", "terminada": f"{db.ahora():%Y-%m-%dT%H:%M:%S}", "horometro": 120.5, "kilometraje": None,
         "tareas": [{**t, "resultado": "Conforme", "comentario": ""} for t in d["tareas"][str(i["equipo_id"])]],
         "fotos": [{"id": str(uuid.uuid4()), "tarea_id": None, "origen": "Cámara", "fecha": "2026-12-20T08:15:00"}],
         "pedidos": [{"codigo": "", "material": "Faja", "cantidad": 2, "creado": f"{db.ahora():%Y-%m-%dT%H:%M:%S}"}]}
    return {**r, **cambios}


def subir(api, s, r):
    for f in r["fotos"]:
        assert api("foto", JPG, s, x_envio=r["envio"], x_foto=f["id"])[0] == 200


def mandar(api, s, r):
    subir(api, s, r)
    return api("enviar", r, s)


def contar(tabla, donde="TRUE"):
    return int(db.leer(f"SELECT COUNT(*) AS n FROM {tabla} WHERE {donde}")["n"].iloc[0])


def test_ingreso_y_bloqueo(api):
    assert api("ingresar", {"dni": "123"}) == (400, {"error": "El DNI debe tener 8 dígitos."})
    for _ in range(5):
        assert api("ingresar", {"dni": "99999999"})[0] == 403
    assert api("ingresar", {"dni": "99999999"})[0] == 429
    assert api("ingresar", {"dni": "10000003"})[0] == 403  # inspector inactivo
    s = entrar(api)
    assert api("datos", sesion=s)[1]["inspector"]["nombre"] == "INSPECTOR DEMO UNO"
    assert api("datos", sesion="otra")[0] == 401
    assert s not in db.leer("SELECT clave_hash FROM sesiones_movil").to_csv()
    db.ejecutar(text("UPDATE inspectores SET activo = false WHERE dni = '01234567'"))
    assert api("datos", sesion=s)[0] == 401


def test_codigo_de_empresa(api):
    db.ejecutar(text("UPDATE parametros SET valor = 'Sí' WHERE clave = 'pedir_codigo_empresa'"))
    e, d = api("ingresar", {"dni": "01234567", "codigo": "DEMO2"})
    assert e == 403 and d["pide_codigo"]
    assert api("ingresar", {"dni": "01234567", "codigo": " demo1 "})[0] == 200


def test_solo_ve_las_ot_de_su_empresa(api):
    d = api("datos", sesion=entrar(api))[1]
    assert {i["ot"] for i in d["inspecciones"]} == {"90000001", "90000002", "90000003", "90000004"}
    assert all(d["tareas"][str(i["equipo_id"])] for i in d["inspecciones"])
    assert "inactiva" not in json.dumps(d["tareas"], ensure_ascii=False)


def test_registra_una_sola_vez_aunque_se_repita(api):
    s = entrar(api)
    r = armar(api, s)
    r["tareas"][1].update(resultado="Disconforme", comentario="Pastilla gastada")
    r["fotos"].append({"id": str(uuid.uuid4()), "tarea_id": r["tareas"][1]["tarea_id"], "origen": "Galería", "fecha": "2026-12-20T08:15:00"})
    assert api("enviar", r, s)[1]["faltan"] == [f["id"] for f in r["fotos"]]
    subir(api, s, r)
    with ThreadPoolExecutor(4) as grupo:
        assert {(e, d["estado"]) for e, d in grupo.map(lambda _: api("enviar", r, s), range(4))} == {(200, "Registrado")}
    assert api("enviar", r, s)[1]["estado"] == "Registrado"
    f = adm.realizadas().iloc[0]
    assert (f["ot"], f["horometro"], f["disconformes"], f["inspector"]) == ("90000002", 120.5, 1, "INSPECTOR DEMO UNO")
    tareas, fotos = adm.detalle(f["id"])
    assert len(tareas) == 3 and "Pastilla gastada" in set(tareas["comentario"]) and len(fotos) == 2
    assert all(x in Almacen.fotos for x in fotos["ruta"]) and Almacen.claves == {"sb_secret_x"}
    assert adm.pedidos()["material"].tolist() == ["Faja"] and adm.por_revisar().empty
    antes = Almacen.fotos[fotos["ruta"][0]]  # una foto ya registrada no se puede cambiar
    api("foto", JPG + b"otra", s, x_envio=r["envio"], x_foto=r["fotos"][0]["id"])
    assert Almacen.fotos[fotos["ruta"][0]] == antes


def test_dos_celulares_con_la_misma_ot(api):
    db.ejecutar(text("UPDATE inspectores SET empresa_id = 1 WHERE dni = '10000002'"))
    a, b = entrar(api), entrar(api, "10000002")
    ra, rb = armar(api, a), armar(api, b)
    subir(api, a, ra), subir(api, b, rb)
    with ThreadPoolExecutor(2) as grupo:
        r = list(grupo.map(lambda x: api("enviar", x[1], x[0])[1]["estado"], ((a, ra), (b, rb))))
    assert sorted(r) == ["Registrado", "Repetido"]
    assert contar("inspecciones", "estado = 'Realizada'") == 1 and contar("evidencias") == 1
    p = adm.por_revisar()
    assert p["estado"].tolist() == ["Repetido"] and p["contenido"][0]["pedidos"][0]["material"] == "Faja"
    assert p["contenido"][0]["fotos"][0]["ruta"] in Almacen.fotos
    adm.marcar_revisado(p["id"][0])
    assert adm.por_revisar().empty and contar("envios_movil") == 2
    assert api("enviar", ra, b)[0] == 403  # registro ajeno


def test_conserva_el_borrador_hecho_con_internet(api):
    s = entrar(api)
    r = armar(api, s)
    borrador.iniciar(r["inspeccion_id"], 1)
    borrador.responder(r["inspeccion_id"], 1, r["tareas"][0]["tarea_id"], "Disconforme")
    assert mandar(api, s, r)[1]["estado"] == "Registrado"
    p = adm.por_revisar()
    assert p["estado"].tolist() == ["Borrador"] and p["contenido"][0]["tareas"][0]["resultado"] == "Disconforme"
    assert set(adm.detalle(r["inspeccion_id"])[0]["resultado"]) == {"Conforme"}


@pytest.mark.parametrize("cambio", ["UPDATE inspecciones SET empresa_id = 2 WHERE id = :i",
                                    "UPDATE inspecciones SET equipo_id = 2 WHERE id = :i", "DELETE FROM inspecciones WHERE id = :i"])
def test_ot_cambiada_mientras_no_habia_internet(api, cambio):
    s = entrar(api)
    r = armar(api, s)
    db.ejecutar(text(cambio).bindparams(i=r["inspeccion_id"]))
    assert mandar(api, s, r)[1]["estado"] == "No disponible"
    assert api("enviar", r, s)[1]["estado"] == "No disponible"
    p = adm.por_revisar()
    assert p["contenido"][0]["ot"] == "90000002" and contar("resultados", "resultado IS NOT NULL") == 0


def test_rechaza_registros_incompletos(api):
    s = entrar(api)
    r = armar(api, s)
    subir(api, s, r)
    t = r["tareas"]
    for malo in ({"tareas": []}, {"tareas": [{**t[0], "resultado": None}, *t[1:]]}, {"fotos": []}, {"horometro": -1}, {"envio": "x"},
                 {"tareas": [{**t[0], "resultado": "Disconforme"}, *t[1:]]}, {"tareas": [t[0], t[0]]},
                 {"pedidos": [{"material": "", "cantidad": 1}]}, {"pedidos": [{"material": "x", "cantidad": 0}]}):
        assert api("enviar", {**r, **malo}, s)[0] == 400, malo
    assert api("foto", b"<html>", s, x_envio=r["envio"], x_foto=r["fotos"][0]["id"])[0] == 400
    assert contar("envios_movil") == 0 and contar("inspecciones", "estado = 'Realizada'") == 0


def test_un_reloj_adelantado_no_deja_fechas_futuras(api):
    s = entrar(api)
    r = armar(api, s, terminada="2031-01-01T00:00:00")
    r["fotos"][0]["fecha"] = "2031-01-01T00:00:00"
    assert mandar(api, s, r)[1]["estado"] == "Registrado"
    assert contar("inspecciones", "realizada > now()") == 0 and contar("evidencias", "fecha_foto > now()") == 0
