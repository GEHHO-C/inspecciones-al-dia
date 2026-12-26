/* Pantallas de la app del celular. Cada respuesta y cada foto se guarda en el celular al momento. */
"use strict";
const pagina = document.getElementById("pagina"), red = document.getElementById("red");
const SIN_PRIMERA = "Para ingresar por primera vez en este celular necesitas internet.";
let yo = null, vista = null, instalar = null, enviando = false, errorEnvio = "";

/** Crea un elemento. El texto siempre entra como texto, nunca como HTML. */
function h(etiqueta, props = {}, ...hijos) {
  const e = document.createElement(etiqueta);
  for (const [k, v] of Object.entries(props)) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k in e && k !== "role" && k !== "list") e[k] = v;
    else e.setAttribute(k, v);
  }
  e.append(...hijos.flat().filter((x) => x !== null && x !== undefined && x !== false && x !== ""));
  return e;
}
const boton = (texto, onclick, extra = {}) => h("button", { type: "button", onclick, ...extra }, texto);
const principal = (texto, onclick, extra = {}) => boton(texto, onclick, { className: "principal", ...extra });
const aviso = (tipo, ...hijos) => h("div", { className: `aviso ${tipo}`, role: tipo === "error" ? "alert" : "status" }, ...hijos);
const fecha = (iso) => iso.slice(0, 10).split("-").reverse().join("/");
const campo = (texto, control) => h("label", { className: "campo" }, texto, control);
const numero = (v) => { const n = parseFloat(String(v).replace(",", ".")); return Number.isFinite(n) ? n : null; };

function mostrar(...hijos) {
  document.body.classList.remove("ingreso");
  pagina.replaceChildren(...hijos.flat().filter(Boolean));
}

/** Muestra la pantalla `f` desde arriba. */
async function ir(f, ...args) {
  vista = f;
  if (f === checklist) history.pushState({}, "");  // el botón Atrás del celular vuelve a la lista
  await f(...args);
  scrollTo(0, 0);
}

function verRed() {
  red.className = navigator.onLine ? "" : "sin";
  red.textContent = navigator.onLine ? "Con internet" : "Sin internet";
}

async function intentar(f, donde) {
  try { return await f(); } catch (e) {
    console.error(e);
    const texto = e?.name === "QuotaExceededError" ? "El celular no tiene espacio. Libera memoria y vuelve a intentarlo."
      : e?.message || "No se pudo guardar. Vuelve a intentarlo.";
    donde.replaceChildren(aviso("error", texto));
  }
}

// ---------- ingreso ----------
async function ingreso(motivo) {
  const caja = h("div"), dni = h("input", { inputMode: "numeric", maxLength: 8, autocomplete: "off", placeholder: "8 dígitos" });
  const codigo = h("input", { maxLength: 20, autocomplete: "off" }), conCodigo = campo("Código de empresa", codigo);
  conCodigo.hidden = localStorage.pideCodigo !== "1";
  const entrar = principal("Ingresar", null, { type: "submit" });
  const formulario = h("form", { className: "tarjeta", onsubmit: async (e) => {
    e.preventDefault();
    entrar.disabled = true;
    await intentar(() => ingresar(dni.value.trim(), codigo.value, conCodigo), caja);
    entrar.disabled = false;
  } }, campo("DNI", dni), conCodigo, entrar, caja);
  if (motivo) caja.append(aviso("info", motivo));
  mostrar(h("img", { className: "logo", src: "logo.png", alt: "Volcan" }), h("h1", {}, "Inspecciones al día"), formulario, ayudaInstalar());
  document.body.classList.add("ingreso");
}

async function ingresar(dni, codigo, conCodigo) {
  if (!/^\d{8}$/.test(dni)) throw new Error("El DNI debe tener 8 dígitos.");
  let s;
  try {
    const d = await pedir("ingresar", { dni, codigo });
    s = { ...d.inspector, dni, sesion: d.sesion, vencida: false };
    await guardar("sesiones", s);
    localStorage.pideCodigo = codigo ? "1" : "";
  } catch (e) {
    if (e instanceof Rechazo && e.datos.pide_codigo) { localStorage.pideCodigo = "1"; conCodigo.hidden = false; }
    if (!(e instanceof SinRed)) throw e;
    s = (await todos("sesiones")).find((x) => x.dni === dni);
    if (!s) throw new Error(SIN_PRIMERA);
  }
  yo = s;
  localStorage.inspector = s.id;
  navigator.storage?.persist?.();  // pide al celular que no borre estos datos para hacer espacio
  if (navigator.onLine) try { await descargar(s); } catch { /* la lista dice de cuándo son los datos */ }
  await ir(lista);
  sincronizar();
}

const instalada = () => matchMedia("(display-mode: standalone)").matches || navigator.standalone;
function ayudaInstalar() {
  if (instalada()) return null;
  if (instalar) {
    return boton("Instalar en este celular", async () => { const p = instalar; instalar = null; await p.prompt(); vista?.(); });
  }
  return h("p", { className: "suave" }, /iPhone|iPad/.test(navigator.userAgent)
    ? "Para instalarla: en Safari toca Compartir y luego Agregar a inicio. Ingresa después desde el ícono."
    : "Para instalarla: abre el menú de Chrome y toca Instalar app o Agregar a la pantalla principal.");
}

// ---------- lista ----------
const lunes = () => {
  const d = new Date(ahora().slice(0, 10) + "T00:00:00Z"), ini = d.getTime() - ((d.getUTCDay() + 6) % 7) * 86400_000;
  return [ini, ini + 7 * 86400_000].map((x) => new Date(x).toISOString().slice(0, 10));
};

function etiqueta(i, r) {  // core/reglas: etiqueta y color_etiqueta, más lo que está en este celular
  if (r?.estado === "porEnviar") return ["Por enviar", "azul"];
  if (r?.estado === "conError") return ["No se pudo enviar", "rojo"];
  if (r?.resultado === "No disponible") return ["En revisión", "gris"];
  if (i.estado === "Realizada" || r?.estado === "enviado") return ["Realizada", "hecha"];
  const hoy = ahora().slice(0, 10);
  if (i.fecha_limite < hoy) return ["Vencida", "rojo"];
  return [r || i.borrador ? "En curso" : "Pendiente", i.fecha_limite === hoy ? "amarillo" : "verde"];
}

async function lista() {
  const d = await leer("descargas", yo.id), mios = (await todos("registros")).filter((r) => r.inspector_id === yo.id);
  yo = await leer("sesiones", yo.id);
  // lo que no se registró porque la OT cambió se muestra aparte: esa inspección todavía hay que hacerla
  const anulado = (r) => r.estado === "enviado" && r.resultado === "No disponible";
  const de = new Map(mios.filter((r) => !anulado(r)).map((r) => [r.inspeccion_id, r])), [, fin] = lunes();
  const semana = (d?.inspecciones ?? []).filter((i) => i.fecha_limite < fin);
  const siguiente = (d?.inspecciones ?? []).filter((i) => i.fecha_limite >= fin);
  const hecha = (i) => i.estado === "Realizada" || ["porEnviar", "enviado"].includes(de.get(i.id)?.estado);
  // registros cuya OT ya no está en la lista: no se ocultan mientras no se hayan enviado
  const conocidas = new Set((d?.inspecciones ?? []).map((i) => i.id));
  const sueltos = mios.filter((r) => anulado(r) || (!conocidas.has(r.inspeccion_id) && r.estado !== "enviado"));
  const orden = (a, b) => hecha(a) - hecha(b);
  mostrar(
    h("div", {}, h("h1", {}, `Bienvenido, ${yo.nombre}`), h("p", { className: "suave" }, `${yo.puesto} · ${yo.empresa}`)),
    estadoEnvio(mios), avance(semana, hecha, d?.parametros),
    d ? null : aviso("info", "Conéctate a internet y toca Actualizar para descargar tus OT."),
    d && !semana.length && aviso("info", "Tu empresa no tiene inspecciones programadas esta semana."),
    ...sueltos.map((r) => tarjeta({ ...r, id: r.inspeccion_id, estado: "Pendiente" }, r)),
    ...[...semana].sort(orden).map((i) => tarjeta(i, de.get(i.id), d)),
    siguiente.length ? h("h2", {}, "Semana siguiente") : null,
    ...[...siguiente].sort(orden).map((i) => tarjeta(i, de.get(i.id), d)),
    ayudaInstalar(),
    boton("Salir", async () => { delete localStorage.inspector; yo = null; await ir(ingreso); }));
}

function estadoEnvio(mios) {
  const n = mios.filter((r) => r.estado === "porEnviar").length, d = h("div", { className: "tarjeta" });
  const cuando = h("p", { className: "suave" });
  leer("descargas", yo.id).then((x) => { cuando.textContent = x ? `OT actualizadas el ${fechaLarga(x.actualizado).replace(" ", " a las ")}` : "Todavía no se descargan tus OT."; });
  if (yo.vencida) {
    d.append(aviso("error", "Tu ingreso venció o tu acceso cambió. Vuelve a ingresar con tu DNI; lo guardado en este celular no se pierde."),
      principal("Volver a ingresar", () => ir(ingreso)));
    return d;
  }
  if (n) d.append(h("b", {}, n === 1 ? "1 inspección por enviar" : `${n} inspecciones por enviar`),
    h("p", {}, "Se enviará cuando haya internet. No borres la app hasta entonces."));
  if (errorEnvio) d.append(aviso("info", errorEnvio));
  d.append(cuando, boton(enviando ? "Conectando…" : n ? "Enviar y actualizar ahora" : "Actualizar", () => sincronizar(true), { disabled: enviando }));
  return d;
}

function avance(semana, hecha, p = { amarillo: 50, verde: 90 }) {  // core/reglas: avance y semaforo
  const n = semana.filter(hecha).length, pct = semana.length ? Math.floor(n * 100 / semana.length + .5) : 0;
  const [texto, color] = !semana.length ? ["Sin asignaciones", "gris"] : pct >= p.verde ? ["Verde", "verde"]
    : pct >= p.amarillo ? ["Amarillo", "amarillo"] : ["Rojo", "rojo"];
  const barra = h("i");
  barra.style.width = `${pct}%`;
  const [ini, fin] = lunes(), ultimo = new Date(Date.parse(fin) - 86400_000).toISOString();
  return [h("p", {}, h("strong", {}, "Avance de tu empresa"), ` · Semana del ${fecha(ini).slice(0, 5)} al ${fecha(ultimo).slice(0, 5)}`),
    h("div", { className: "avance" }, h("b", {}, `${pct} %`), h("div", { className: "barra" }, barra),
      h("div", {}, `${n} de ${semana.length} realizadas`, h("span", { className: `marca ${color}` }, texto)))];
}

const detalle = (i) => [i.modelo, i.ubicacion, i.fecha_limite && `Programada: ${fecha(i.fecha_limite)}`].filter(Boolean).join(" · ");

function tarjeta(i, r, d) {
  const [texto, color] = etiqueta(i, r), caja = h("div");
  const t = h("div", { className: "tarjeta" }, h("span", { className: `marca ${color}` }, texto),
    h("div", {}, i.ot ? h("div", {}, h("strong", {}, `OT ${i.ot}`)) : null, h("strong", {}, i.codigo), ` · ${i.equipo}`),
    h("p", { className: "suave" }, detalle(i)));
  if (r?.aviso && r.resultado !== "Registrado") t.append(aviso(r.estado === "conError" ? "error" : "info", r.aviso));
  if (i.estado === "Realizada") {
    if (i.envio) t.append(h("p", { className: "suave" }, `Realizada por ${i.envio}`));
    if (!r || r.estado === "enviado" || r.estado === "porEnviar") return t;
    t.append(aviso("info", "Otra persona ya la envió. Si terminas la tuya, quedará guardada para que el administrador la revise."));
  }
  if (r && ["porEnviar", "enviado"].includes(r.estado)) return t;
  if (!r && i.borrador && i.inicio) t.append(h("p", { className: "suave" }, `${i.inicio} ya la inició con internet. Coordina antes de hacerla aquí.`));
  if (!r && !d?.tareas[i.equipo_id]?.length) {
    t.append(aviso("info", "El checklist de este equipo no tiene tareas. Comunícate con tu administrador."));
    return t;
  }
  t.append(principal(r ? "Continuar" : "Iniciar", () => intentar(async () => ir(checklist, r?.envio ?? await iniciar(i, d.tareas[i.equipo_id])), caja)), caja);
  return t;
}

async function iniciar(i, tareas) {
  const envio = crypto.randomUUID();
  await guardar("registros", { envio, inspector_id: yo.id, inspeccion_id: i.id, equipo_id: i.equipo_id, ot: i.ot, codigo: i.codigo,
    equipo: i.equipo, modelo: i.modelo, ubicacion: i.ubicacion, fecha_limite: i.fecha_limite, estado: "borrador", iniciada: ahora(),
    tareas: tareas.map((t) => ({ ...t, resultado: null, comentario: "" })), pedidos: [], horometro: null, kilometraje: null });
  return envio;
}

// ---------- checklist ----------
async function checklist(envio) {
  const r = await leer("registros", envio);
  if (!r || !["borrador", "conError"].includes(r.estado)) return ir(lista);
  let fotos = await fotosDe(envio);
  const maximo = (await leer("descargas", yo.id))?.parametros.max_fotos ?? 5;
  const errores = h("div"), falta = h("div"), terminar = principal("Terminar inspección", () => intentar(cerrar, errores));
  let cola = Promise.resolve();
  /** Guarda en orden, una copia por vez. */
  const grabar = () => { const copia = structuredClone(r); cola = cola.catch(() => {}).then(() => guardar("registros", copia)); return intentar(() => cola, errores); };
  const revisar = () => {
    const sin = r.tareas.filter((t) => !t.resultado).length;
    const sinFoto = r.tareas.filter((t) => t.resultado === "Disconforme" && !fotos.some((f) => f.tarea_id === t.tarea_id)).length;
    const l = [sin && `Tareas por responder: ${sin}`, sinFoto && `Tareas disconformes sin foto: ${sinFoto}`,
      !fotos.some((f) => f.tarea_id === null) && "Falta la foto de prueba de la inspección"].filter(Boolean);
    terminar.disabled = l.length > 0;
    falta.replaceChildren(...(l.length ? [aviso("", h("strong", {}, "Para terminar falta:"), h("ul", {}, l.map((x) => h("li", {}, x))))] : []));
    return !l.length;
  };
  async function agregarFoto(tarea_id, archivo, origen, cuando) {
    const bytes = await prepararFoto(archivo, r.codigo, cuando, origen);
    const f = { id: crypto.randomUUID(), envio, tarea_id, origen, fecha: cuando, bytes, subida: false };
    await guardar("fotos", f);
    fotos.push(f);
  }
  const quitarFotos = async (cuales) => {
    for (const f of cuales) await borrar("fotos", f.id);
    fotos = fotos.filter((f) => !cuales.includes(f));
  };
  const verFoto = (f, despues) => {
    const url = URL.createObjectURL(new Blob([f.bytes], { type: "image/jpeg" }));
    return [h("img", { className: "foto", alt: "Foto guardada", src: url, onload: () => URL.revokeObjectURL(url) }),
      boton("Quitar foto", () => intentar(async () => { await quitarFotos([f]); despues(); revisar(); }, errores))];
  };
  const pedirFoto = (tarea_id, despues) => selectorFoto(async (...x) => { await agregarFoto(tarea_id, ...x); despues(); revisar(); });

  const tarea = (t, n) => {
    const caja = h("div", { className: "tarjeta" });
    const pintar = () => {
      const opcion = (v) => boton(v, () => intentar(async () => {
        if (t.resultado === v) return;
        t.resultado = v;
        if (v === "Conforme") { t.comentario = ""; await quitarFotos(fotos.filter((f) => f.tarea_id === t.tarea_id)); }
        await grabar(); pintar(); revisar();
      }, errores), { role: "radio", "aria-checked": String(t.resultado === v) });
      const foto = fotos.find((f) => f.tarea_id === t.tarea_id), id = `t${t.tarea_id}`;
      caja.replaceChildren(h("div", { id }, `${n}. ${t.descripcion}`),
        h("div", { className: "opciones", role: "radiogroup", "aria-labelledby": id }, opcion("Conforme"), opcion("Disconforme")));
      if (t.resultado !== "Disconforme") return;
      caja.append(...(foto ? verFoto(foto, pintar) : [h("strong", {}, "Foto obligatoria"), pedirFoto(t.tarea_id, pintar)]),
        campo("Comentario (opcional)", h("textarea", { rows: 2, maxLength: 500, value: t.comentario ?? "",
          oninput: (e) => { t.comentario = e.target.value; grabar(); } })));
    };
    pintar();
    return caja;
  };
  const medida = (texto, k) => campo(texto, h("input", { inputMode: "decimal", value: r[k] ?? "",
    oninput: (e) => { const n = numero(e.target.value); r[k] = n !== null && n >= 0 ? n : null; grabar(); },
    onchange: (e) => { e.target.value = r[k] ?? ""; } }));

  const prueba = h("div", { className: "tarjeta" });
  const pintarPrueba = () => {
    const suyas = fotos.filter((f) => f.tarea_id === null);
    prueba.replaceChildren(h("p", { className: "suave" }, `${suyas.length} de ${maximo}. Mínimo 1.`),
      ...suyas.flatMap((f) => verFoto(f, pintarPrueba)), ...(suyas.length < maximo ? [pedirFoto(null, pintarPrueba)] : []));
  };
  pintarPrueba();

  const pedidos = h("div", { className: "tarjeta" }), cp = h("input", { maxLength: 40, placeholder: "Si lo conoces" });
  const mat = h("input", { maxLength: 150 }), can = h("input", { inputMode: "decimal" }), errorPedido = h("div");
  const pintarPedidos = () => pedidos.replaceChildren(
    ...r.pedidos.map((p) => h("div", { className: "tarjeta" }, h("div", {}, h("strong", {}, `${p.cantidad} × `), p.material),
      h("p", { className: "suave" }, p.codigo || "Sin código"),
      boton("Quitar pedido", async () => { r.pedidos = r.pedidos.filter((x) => x !== p); await grabar(); pintarPedidos(); }))),
    campo("Código SAP / N.º de parte", cp), campo("Nombre del material", mat), campo("Cantidad", can), errorPedido,
    boton("Agregar pedido", () => { errorPedido.replaceChildren(); return intentar(async () => {
      const material = mat.value.trim(), cantidad = numero(can.value);
      if (!material) throw new Error("Escribe el nombre del material.");
      if (!(cantidad > 0)) throw new Error("La cantidad debe ser mayor que 0.");
      r.pedidos.push({ codigo: cp.value.trim(), material, cantidad, creado: ahora() });
      await grabar();
      cp.value = mat.value = can.value = "";
      pintarPedidos();
    }, errorPedido); }));
  pintarPedidos();

  async function cerrar() {
    if (cp.value.trim() || mat.value.trim() || can.value.trim()) {
      throw new Error("Tienes un pedido escrito sin agregar. Toca Agregar pedido o borra esos datos.");
    }
    if (!revisar()) return;
    await cola;
    await guardar("registros", { ...r, estado: "porEnviar", aviso: "", terminada: r.terminada ?? ahora() });
    navigator.serviceWorker?.ready.then((s) => s.sync?.register("enviar")).catch(() => {});
    await ir(terminada, envio);
    sincronizar();
  }

  mostrar(h("div", {}, h("h1", {}, `${r.codigo} · ${r.equipo}`), r.ot ? h("strong", {}, `OT ${r.ot}`) : null,
      h("p", { className: "suave" }, detalle(r))),
    r.estado === "conError" ? aviso("error", `No se pudo enviar: ${r.aviso}`) : null,
    ...r.tareas.map((t, n) => tarea(t, n + 1)),
    medida("Horómetro (h), opcional", "horometro"), medida("Kilometraje (km), opcional", "kilometraje"),
    h("h2", {}, "Fotos de prueba"), prueba, h("h2", {}, "Pedidos de materiales (opcional)"), pedidos,
    falta, errores, terminar, boton("Guardar y volver", async () => { await cola.catch(() => {}); ir(lista); }),
    descartar(envio, errores));
  revisar();
}

function descartar(envio, errores) {
  const caja = h("div", { className: "tarjeta" }, h("p", {}, "Se borrarán las respuestas, fotos y pedidos guardados en este celular. No se puede deshacer."),
    boton("Sí, descartar", () => intentar(async () => { await limpiar(envio); await ir(lista); }, errores)),
    boton("Cancelar", () => { caja.hidden = true; abrir.hidden = false; }));
  caja.hidden = true;
  const abrir = boton("Descartar", () => { caja.hidden = false; abrir.hidden = true; });
  return h("div", {}, abrir, caja);
}

/** Tomar o adjuntar una foto. Si el archivo adjunto no trae su fecha, la pregunta. */
function selectorFoto(alElegir) {
  const caja = h("div", { className: "tarjeta" }), error = h("div");
  const usar = (archivo, origen, cuando) => intentar(async () => {
    error.replaceChildren(aviso("info", "Guardando la foto…"));
    await alElegir(archivo, origen, cuando);
  }, error);
  const elegir = (texto, props, alCambiar) => h("label", { className: "boton" }, texto,
    h("input", { type: "file", onchange: (e) => { const a = e.target.files[0]; e.target.value = ""; if (a) alCambiar(a); }, ...props }));
  const adjuntar = async (a) => {
    const suya = fechaExif(await a.arrayBuffer());
    if (suya && suya <= ahora()) return usar(a, "Galería", suya);
    const cuando = h("input", { type: "datetime-local", max: ahora().slice(0, 16) });
    error.replaceChildren();
    caja.replaceChildren(aviso("info", "La foto no trae su fecha. Indica cuándo se tomó."), campo("Fecha y hora", cuando), error,
      principal("Guardar foto", () => {
        if (!cuando.value) return error.replaceChildren(aviso("error", "Falta la fecha de la foto."));
        if (cuando.value.slice(0, 16) > ahora().slice(0, 16)) return error.replaceChildren(aviso("error", "La fecha de la foto no puede ser futura."));
        return usar(a, "Galería", cuando.value.slice(0, 16) + ":00");
      }), boton("Cancelar", inicio));
  };
  const inicio = () => caja.replaceChildren(h("div", { className: "dos" },
    elegir("Tomar foto", { accept: "image/*", capture: "environment" }, (a) => usar(a, "Cámara", ahora())),
    elegir("Adjuntar foto", { accept: "image/*" }, (a) => intentar(() => adjuntar(a), error))), error);
  inicio();
  return caja;
}

async function terminada(envio) {
  const r = await leer("registros", envio);
  if (!r) return ir(lista);
  const listo = r.estado === "enviado";
  mostrar(h("h1", {}, listo ? (r.resultado === "Registrado" ? "Inspección enviada" : "Registro guardado para revisión") : r.estado === "conError" ? "No se pudo enviar" : "Inspección guardada en tu celular"),
    h("p", {}, r.ot ? `OT ${r.ot} · ` : "", `${r.codigo} · ${r.equipo}`),
    listo ? aviso(r.resultado === "Registrado" ? "bien" : "info", r.aviso)
      : r.estado === "conError" ? aviso("error", r.aviso)
      : aviso("info", "Se enviará cuando haya internet. Abre la app cuando tengas señal y no la borres hasta que diga Realizada."),
    principal("Volver a las inspecciones", () => ir(lista)));
  vista = () => terminada(envio);
}

// ---------- envío ----------
/** Envía lo pendiente y descarga las OT. Solo vuelve a pintar las pantallas donde no se está escribiendo. */
async function sincronizar(pedido = false) {
  if (enviando) return;
  const refrescar = async () => { if (yo && vista && vista !== checklist && vista !== ingreso) await vista(); };
  enviando = true;
  errorEnvio = "";
  if (pedido) await refrescar();
  try {
    await enviarTodo();
    const s = yo && await leer("sesiones", yo.id);
    if (s && !s.vencida) await descargar(s);
  } catch (e) {
    if (pedido) errorEnvio = e instanceof SinRed ? "No hay conexión con el servicio. Se volverá a intentar solo." : e.message;
  } finally {
    enviando = false;
    await refrescar();
  }
}

addEventListener("online", () => { verRed(); sincronizar(); });
addEventListener("offline", verRed);
document.addEventListener("visibilitychange", () => { if (!document.hidden) { verRed(); sincronizar(); } });
setInterval(() => { if (!document.hidden) sincronizar(); }, 120_000);
canal.onmessage = () => { if (yo && vista && vista !== checklist && vista !== ingreso) vista(); };
addEventListener("beforeinstallprompt", (e) => { e.preventDefault(); instalar = e; if (vista === ingreso || vista === lista) vista(); });
addEventListener("popstate", () => { if (yo && vista !== lista) ir(lista); });

(async () => {
  verRed();
  navigator.serviceWorker?.register("sw.js").catch((e) => console.error(e));
  try {
    yo = localStorage.inspector ? await leer("sesiones", +localStorage.inspector) : null;
    await ir(yo ? lista : ingreso);
  } catch (e) {
    console.error(e);
    mostrar(aviso("error", "Este navegador no permite guardar datos. Abre la app desde Chrome o Safari, sin modo privado."));
    return;
  }
  sincronizar();
})();
