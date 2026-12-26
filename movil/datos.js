/* Lo que se guarda en el celular y su envío. Lo usan la app y el service worker, que envía aunque la app esté cerrada. */
"use strict";
const API = self.location.hostname === "localhost" ? "http://localhost:8787/movil"
  : "https://ohaksvryxjluqomepfkl.supabase.co/functions/v1/movil";
const LIMA = 5 * 3600_000;  // Perú no cambia de hora
const ahora = (ms = Date.now()) => new Date(ms - LIMA).toISOString().slice(0, 19);
const canal = new BroadcastChannel("inspecciones");

// ---------- base del celular ----------
// sesiones: {id, dni, nombre, puesto, empresa, sesion, vencida}   descargas: lo que dio el servicio, por inspector
// registros: una inspección hecha aquí; estado: borrador, porEnviar, conError o enviado   fotos: {id, envio, bytes…}
let conexion;
function base() {
  conexion ??= new Promise((bien, mal) => {
    const p = indexedDB.open("inspecciones", 1);
    p.onupgradeneeded = () => {
      p.result.createObjectStore("sesiones", { keyPath: "id" });
      p.result.createObjectStore("descargas", { keyPath: "id" });
      p.result.createObjectStore("registros", { keyPath: "envio" });
      p.result.createObjectStore("fotos", { keyPath: "id" }).createIndex("envio", "envio");
    };
    p.onsuccess = () => {
      p.result.onclose = () => { conexion = undefined; };
      p.result.onversionchange = () => { p.result.close(); conexion = undefined; };
      bien(p.result);
    };
    p.onerror = () => { conexion = undefined; mal(p.error); };
  });
  return conexion;
}

/** Ejecuta `f` en una transacción; termina cuando el celular ya guardó todo. */
async function operar(almacenes, modo, f) {
  const t = (await base()).transaction(almacenes, modo, modo === "readwrite" ? { durability: "strict" } : undefined);
  return new Promise((bien, mal) => {
    let r;
    t.oncomplete = () => bien(r && "result" in r ? r.result : undefined);
    t.onabort = t.onerror = () => mal(t.error);
    r = f(...[almacenes].flat().map((n) => t.objectStore(n)));
  });
}
const leer = (almacen, id) => operar(almacen, "readonly", (s) => s.get(id));
const todos = (almacen) => operar(almacen, "readonly", (s) => s.getAll());
const guardar = (almacen, x) => operar(almacen, "readwrite", (s) => s.put(x));
const borrar = (almacen, id) => operar(almacen, "readwrite", (s) => s.delete(id));
const fotosDe = (envio) => operar("fotos", "readonly", (s) => s.index("envio").getAll(envio));

/** Quita un registro con sus fotos o, con `dejar`, solo las fotos y guarda ese registro. */
async function limpiar(envio, dejar) {
  const ids = (await fotosDe(envio)).map((f) => f.id);
  await operar(["registros", "fotos"], "readwrite", (r, f) => {
    ids.forEach((i) => f.delete(i));
    if (dejar) r.put(dejar); else r.delete(envio);
  });
}

// ---------- servicio ----------
class SinRed extends Error {}
class Rechazo extends Error {
  constructor(estado, datos) { super(datos.error || "No se pudo completar."); this.estado = estado; this.datos = datos; }
}

async function pedir(accion, cuerpo, cabeceras = {}) {
  const corte = new AbortController(), reloj = setTimeout(() => corte.abort(), 60_000);
  try {
    const binario = cuerpo instanceof ArrayBuffer;
    const r = await fetch(`${API}?accion=${accion}`, {
      method: "POST", signal: corte.signal, body: binario ? cuerpo : JSON.stringify(cuerpo ?? {}),
      headers: { "content-type": binario ? "image/jpeg" : "application/json", ...cabeceras },
    });
    const d = await r.json();
    if (r.ok) return d;
    if (r.status >= 500) throw new SinRed();
    throw new Rechazo(r.status, d);
  } catch (e) {
    if (e instanceof Rechazo) throw e;
    throw new SinRed("Sin conexión con el servicio.");  // sin señal, señal débil o una red que pide iniciar sesión
  } finally { clearTimeout(reloj); }
}

async function descargar(sesion) {
  try {
    const d = await pedir("datos", {}, { "x-sesion": sesion.sesion });
    await guardar("descargas", { ...d, id: sesion.id });
    await guardar("sesiones", { ...sesion, ...d.inspector, vencida: false });
    // lo registrado ya aparece en la lista descargada; los avisos de lo que no se registró se dejan una semana
    const hechas = new Set(d.inspecciones.filter((i) => i.estado === "Realizada").map((i) => i.id));
    for (const r of await todos("registros")) {
      if (r.inspector_id !== sesion.id || r.estado !== "enviado") continue;
      const vista = r.resultado === "Registrado" && hechas.has(r.inspeccion_id);
      if (r.recibido < ahora(Date.now() - (vista ? 600_000 : 7 * 86400_000))) await borrar("registros", r.envio);
    }
    return d;
  } catch (e) {
    if (e instanceof Rechazo && e.estado === 401) await guardar("sesiones", { ...sesion, vencida: true });
    throw e;
  }
}

/** Envía todo lo terminado. Repetirlo no duplica nada: el servicio reconoce cada registro por su id. */
function enviarTodo() {
  const tarea = async (turno) => {
    if (!turno) return;  // ya lo está haciendo otra pestaña o el service worker
    for (const r of await todos("registros")) {
      if (r.estado !== "porEnviar") continue;
      const sesion = await leer("sesiones", r.inspector_id);
      if (!sesion || sesion.vencida) continue;
      try {
        await enviarUno(r, sesion);
      } catch (e) {
        if (!(e instanceof Rechazo)) throw e;  // sin red: queda para el próximo intento
        if (e.estado === 401) await guardar("sesiones", { ...sesion, vencida: true });
        else await guardar("registros", { ...r, estado: "conError", aviso: e.message });
      }
      canal.postMessage("cambio");
    }
  };
  return navigator.locks ? navigator.locks.request("envio", { ifAvailable: true }, tarea) : tarea(true);
}

async function enviarUno(r, sesion) {
  const fotos = await fotosDe(r.envio), con = { "x-sesion": sesion.sesion };
  const subir = async (f) => {
    await pedir("foto", f.bytes, { ...con, "x-envio": r.envio, "x-foto": f.id });
    await guardar("fotos", { ...f, subida: true });
  };
  for (const f of fotos) if (!f.subida) await subir(f);
  const cuerpo = { ...r, fotos: fotos.map(({ id, tarea_id, origen, fecha }) => ({ id, tarea_id, origen, fecha })) };
  let d;
  try {
    d = await pedir("enviar", cuerpo, con);
  } catch (e) {
    if (e.estado !== 409 || !e.datos.faltan) throw e;
    for (const f of fotos) if (e.datos.faltan.includes(f.id)) await subir(f);
    d = await pedir("enviar", cuerpo, con);
  }
  await limpiar(r.envio, { envio: r.envio, inspector_id: r.inspector_id, inspeccion_id: r.inspeccion_id, ot: r.ot, codigo: r.codigo,
    equipo: r.equipo, estado: "enviado", resultado: d.estado, aviso: d.mensaje, recibido: ahora() });
}
