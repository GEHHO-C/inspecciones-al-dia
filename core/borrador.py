"""Inspección: iniciar, guardar cada respuesta y foto al momento, descartar y enviar.

La inspección es de la empresa: cualquiera de sus trabajadores la inicia, la continúa o la envía, y todos comparten el
mismo borrador. Todas las funciones comprueban que sea de la empresa del inspector, y las que guardan, que siga Pendiente.
"""
import secrets

from sqlalchemy import delete, func, insert, select, update

from core import almacen, db, fotos, reglas

I, R, E, P = db.inspecciones, db.resultados, db.evidencias, db.pedidos


class NoDisponible(Exception):
    """La inspección no es de su empresa, no existe o ya fue realizada."""


class Incompleta(Exception):
    """No se puede guardar o enviar; el mensaje dice por qué."""


def _de_su_empresa(inspector_id):
    n = db.inspectores
    return I.c.empresa_id == select(n.c.empresa_id).where(n.c.id == inspector_id).scalar_subquery()


def _bloquear(c, insp_id, inspector_id):
    """Fila de la inspección, reservada hasta terminar la transacción."""
    f = c.execute(select(I).where(I.c.id == insp_id, _de_su_empresa(inspector_id))
                  .with_for_update()).mappings().first()
    if not f:
        raise NoDisponible("Esta inspección no está disponible.")
    return f


def _abierta(c, insp_id, inspector_id):
    f = _bloquear(c, insp_id, inspector_id)
    if f["estado"] != "Pendiente":
        raise NoDisponible("Esta inspección ya fue enviada.")
    return f


def abrir(insp_id, inspector_id):
    """Inspección con su equipo, sus tareas, sus fotos y sus pedidos, o None si no es de la empresa de ese inspector."""
    q, p, ot = db.equipos, db.plantillas, db.ots
    inicio, envio = db.inspectores.alias(), db.inspectores.alias()
    with db.engine().connect() as c:
        f = c.execute(select(I, q.c.codigo, q.c.nombre.label("equipo"), p.c.nombre.label("modelo"),
                             ot.c.numero.label("ot"), func.coalesce(ot.c.ubicacion, q.c.ubicacion).label("ubicacion"),
                             inicio.c.nombre.label("inicio"), envio.c.nombre.label("envio"))
                      .join(q, q.c.id == I.c.equipo_id).join(p, p.c.id == q.c.plantilla_id)
                      .outerjoin(ot, ot.c.id == I.c.ot_id)
                      .outerjoin(inicio, inicio.c.id == I.c.iniciada_por)
                      .outerjoin(envio, envio.c.id == I.c.inspector_id)
                      .where(I.c.id == insp_id, _de_su_empresa(inspector_id))).mappings().first()
        if not f:
            return None
        d = dict(f)
        d["tareas"] = [dict(x) for x in c.execute(select(R).where(R.c.inspeccion_id == insp_id)
                                                  .order_by(R.c.orden, R.c.id)).mappings()]
        d["fotos"] = [dict(x) for x in c.execute(select(E).where(E.c.inspeccion_id == insp_id)
                                                 .order_by(E.c.id)).mappings()]
        quien = db.inspectores
        d["pedidos"] = [dict(x) for x in c.execute(
            select(P, quien.c.nombre.label("quien")).join(quien, quien.c.id == P.c.pedido_por)
            .where(P.c.inspeccion_id == insp_id).order_by(P.c.id)).mappings()]
    return d


def faltantes(d) -> list[str]:
    return reglas.faltantes([t["tarea_id"] for t in d["tareas"]],
                            {t["tarea_id"]: t["resultado"] for t in d["tareas"]},
                            {f["tarea_id"] for f in d["fotos"] if f["tarea_id"]},
                            sum(f["tarea_id"] is None for f in d["fotos"]))


def iniciar(insp_id, inspector_id):
    """Copia las tareas activas del modelo. Si ya estaba iniciada, aunque sea por otro, no cambia nada (Continuar)."""
    with db.engine().begin() as c:
        f = _abierta(c, insp_id, inspector_id)
        # si dos la inician a la vez, solo uno copia las tareas
        if not c.execute(update(I).where(I.c.id == insp_id, I.c.iniciada.is_(None)).values(
                iniciada=db.ahora(), iniciada_por=inspector_id)).rowcount:
            return
        t = db.tareas
        lista = c.execute(select(t.c.id, t.c.orden, t.c.descripcion)
                          .join(db.equipos, db.equipos.c.plantilla_id == t.c.plantilla_id)
                          .where(db.equipos.c.id == f["equipo_id"], t.c.activo).order_by(t.c.orden, t.c.id)).all()
        if not lista:
            raise Incompleta("El checklist de este equipo no tiene tareas. Comunícate con tu administrador.")
        c.execute(insert(R), [{"inspeccion_id": insp_id, "tarea_id": i, "orden": o, "descripcion": d}
                              for i, o, d in lista])


def responder(insp_id, inspector_id, tarea_id, resultado):
    """Al pasar a Conforme se borran la foto y el comentario de la tarea."""
    rutas = []
    with db.engine().begin() as c:
        _abierta(c, insp_id, inspector_id)
        valores = {"resultado": resultado}
        if resultado == "Conforme":
            valores["comentario"] = None
            de_tarea = (E.c.inspeccion_id == insp_id, E.c.tarea_id == tarea_id)
            rutas = c.execute(select(E.c.ruta).where(*de_tarea)).scalars().all()
            c.execute(delete(E).where(*de_tarea))
        c.execute(update(R).where(R.c.inspeccion_id == insp_id, R.c.tarea_id == tarea_id).values(**valores))
    almacen.borrar(rutas)


def _guardar_comentarios(c, insp_id, comentarios):
    for tarea_id, texto in comentarios.items():
        c.execute(update(R).where(R.c.inspeccion_id == insp_id, R.c.tarea_id == tarea_id,
                                  R.c.resultado == "Disconforme").values(comentario=(texto or "").strip() or None))


def comentar(insp_id, inspector_id, tarea_id, texto):
    with db.engine().begin() as c:
        _abierta(c, insp_id, inspector_id)
        _guardar_comentarios(c, insp_id, {tarea_id: texto})


def guardar_medidas(insp_id, inspector_id, medidas):
    """medidas: {"horometro": valor} o {"kilometraje": valor}, solo lo que cambió, para no pisar lo de un compañero."""
    with db.engine().begin() as c:
        _abierta(c, insp_id, inspector_id)
        c.execute(update(I).where(I.c.id == insp_id).values(**medidas))


def agregar_foto(insp_id, inspector_id, tarea_id, datos, origen, fecha_foto):
    """tarea_id None = foto de prueba. La fila se guarda solo si el archivo se subió."""
    ahora = db.ahora()
    if fecha_foto > ahora:
        raise Incompleta("La fecha de la foto no puede ser futura.")
    maximo = int(db.parametro("max_fotos_prueba", "5"))
    with db.engine().connect() as c:
        codigo = c.execute(select(db.equipos.c.codigo).join(I, I.c.equipo_id == db.equipos.c.id)
                           .where(I.c.id == insp_id, _de_su_empresa(inspector_id))).scalar()
    if codigo is None:
        raise NoDisponible("Esta inspección no está disponible.")
    imagen = fotos.preparar(datos, fotos.texto_foto(codigo, fecha_foto, origen))
    ruta = f"{ahora:%Y/%m}/insp-{insp_id}/{f't-{tarea_id}' if tarea_id else 'p'}-{secrets.token_hex(4)}.jpg"
    subida = False
    try:
        with db.engine().begin() as c:
            _abierta(c, insp_id, inspector_id)
            hay = c.execute(select(func.count()).select_from(E)
                            .where(E.c.inspeccion_id == insp_id, E.c.tarea_id.is_(None) if tarea_id is None
                                   else E.c.tarea_id == tarea_id)).scalar()
            if tarea_id is None and hay >= maximo:
                raise Incompleta(f"Ya hay {maximo} fotos de prueba, el máximo.")
            if tarea_id is not None:
                res = c.execute(select(R.c.resultado).where(R.c.inspeccion_id == insp_id,
                                                            R.c.tarea_id == tarea_id)).scalar()
                if res != "Disconforme":
                    raise Incompleta("Solo las tareas disconformes llevan foto.")
                if hay:
                    raise Incompleta("Esta tarea ya tiene su foto. Quítala para cambiarla.")
            almacen.subir(ruta, imagen)
            subida = True
            c.execute(insert(E).values(inspeccion_id=insp_id, tarea_id=tarea_id, ruta=ruta, origen=origen,
                                       fecha_foto=fecha_foto, subida=ahora))
    except Exception:
        if subida:
            almacen.borrar([ruta])
        raise


def quitar_foto(insp_id, inspector_id, foto_id):
    with db.engine().begin() as c:
        _abierta(c, insp_id, inspector_id)
        de_foto = (E.c.id == foto_id, E.c.inspeccion_id == insp_id)
        rutas = c.execute(select(E.c.ruta).where(*de_foto)).scalars().all()
        c.execute(delete(E).where(*de_foto))
    almacen.borrar(rutas)


def agregar_pedido(insp_id, inspector_id, codigo, material, cantidad):
    """El código puede faltar; el material y la cantidad, no."""
    codigo, material = (codigo or "").strip(), (material or "").strip()
    if not material:
        raise Incompleta("Escribe el nombre del material.")
    if not cantidad or cantidad <= 0:
        raise Incompleta("La cantidad debe ser mayor que 0.")
    if len(codigo) > 40 or len(material) > 150:
        raise Incompleta("El código admite hasta 40 caracteres y el material, hasta 150.")
    with db.engine().begin() as c:
        _abierta(c, insp_id, inspector_id)
        c.execute(insert(P).values(inspeccion_id=insp_id, codigo=codigo or None, material=material, cantidad=cantidad,
                                   pedido_por=inspector_id, creado=db.ahora()))


def quitar_pedido(insp_id, inspector_id, pedido_id):
    with db.engine().begin() as c:
        _abierta(c, insp_id, inspector_id)
        c.execute(delete(P).where(P.c.id == pedido_id, P.c.inspeccion_id == insp_id))


def descartar(insp_id, inspector_id):
    """Borra respuestas, fotos, pedidos y medidas: la inspección vuelve a estar sin iniciar. Solo puede quien la inició."""
    with db.engine().begin() as c:
        f = _abierta(c, insp_id, inspector_id)
        if f["iniciada"] and f["iniciada_por"] != inspector_id:
            raise Incompleta("Solo puede descartarla quien la inició.")
        rutas = c.execute(select(E.c.ruta).where(E.c.inspeccion_id == insp_id)).scalars().all()
        c.execute(delete(E).where(E.c.inspeccion_id == insp_id))
        c.execute(delete(P).where(P.c.inspeccion_id == insp_id))
        c.execute(delete(R).where(R.c.inspeccion_id == insp_id))
        c.execute(update(I).where(I.c.id == insp_id).values(iniciada=None, iniciada_por=None, horometro=None, kilometraje=None))
    almacen.borrar(rutas)


def enviar(insp_id, inspector_id, horometro, kilometraje, comentarios=None) -> bool:
    """Registra la inspección en una sola transacción. False si ya estaba enviada (segundo toque)."""
    with db.engine().begin() as c:
        f = _bloquear(c, insp_id, inspector_id)
        if f["estado"] == "Realizada":
            return False
        if not f["iniciada"]:
            raise Incompleta("La inspección no se ha iniciado.")
        _guardar_comentarios(c, insp_id, comentarios or {})
        falta = faltantes({
            "tareas": c.execute(select(R.c.tarea_id, R.c.resultado).where(R.c.inspeccion_id == insp_id)).mappings().all(),
            "fotos": c.execute(select(E.c.tarea_id).where(E.c.inspeccion_id == insp_id)).mappings().all()})
        if falta:
            raise Incompleta("Falta completar: " + "; ".join(falta) + ".")
        n = c.execute(update(I).where(I.c.id == insp_id, I.c.estado == "Pendiente").values(
            estado="Realizada", realizada=db.ahora(), inspector_id=inspector_id, horometro=horometro, kilometraje=kilometraje)).rowcount
        return n == 1
