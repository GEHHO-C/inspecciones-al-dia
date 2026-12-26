// Servicio de la app del celular: ingreso con DNI, descarga de las OT y recepción de lo registrado sin internet.
// Se publica en Supabase como Edge Function «movil», sin verificación JWT: cada pedido se comprueba aquí con su sesión.
import postgres from "npm:postgres@3.4.7";

const env = (k: string) => Deno.env.get(k) ?? "";
const sql = postgres(env("SUPABASE_DB_URL"), { prepare: false, max: 3, idle_timeout: 20, connect_timeout: 15 });
const CUBO = env("BUCKET_FOTOS") || "evidencias";
const DIAS_SESION = 60;
const MAX_FOTO = 4_000_000;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/;

// Los mismos textos y límites que core/auth.py
const DNI_LARGO = "El DNI debe tener 8 dígitos.";
const DNI_NO_REGISTRADO = "DNI no registrado. Comunícate con tu administrador.";
const CODIGO_NO_COINCIDE = "El DNI o el código de empresa no están registrados. Comunícate con tu administrador.";
const DEMASIADOS = "Demasiados intentos. Vuelve a intentarlo en 15 minutos.";
const MAX_INTENTOS = 5, MAX_FALLIDOS_TOTAL = 30, BLOQUEO = 15 * 60_000;

const CORS = {
  "access-control-allow-origin": "*",
  "access-control-allow-headers": "content-type, x-sesion, x-envio, x-foto",
  "access-control-allow-methods": "POST, OPTIONS",
};

class Fallo extends Error {
  constructor(public estado: number, mensaje: string, public extra: Record<string, unknown> = {}) {
    super(mensaje);
  }
}

const responder = (datos: unknown, status = 200) =>
  new Response(JSON.stringify(datos), { status, headers: { ...CORS, "content-type": "application/json", "cache-control": "no-store" } });

/** Hora de Lima sin zona, como la guarda el resto de la app. */
const lima = (ms = Date.now()) => new Date(ms - 5 * 3600_000).toISOString().slice(0, 19);
const milis = (iso: string) => Date.parse(iso + "-05:00");

async function huella(texto: string) {
  const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(texto));
  return Array.from(new Uint8Array(h), (b) => b.toString(16).padStart(2, "0")).join("");
}

// deno-lint-ignore no-explicit-any
type Fila = Record<string, any>;

async function parametros() {
  const filas = await sql`SELECT clave, valor FROM parametros`;
  return Object.fromEntries(filas.map((f: Fila) => [f.clave, f.valor]));
}

// ---------- ingreso ----------
async function bloqueado(c: postgres.TransactionSql, maximo: number, dni?: string) {
  const f = dni
    ? await c`SELECT to_char(fecha, 'YYYY-MM-DD"T"HH24:MI:SS') AS fecha FROM ingresos WHERE NOT exito AND dni = ${dni}
        AND id > COALESCE((SELECT MAX(id) FROM ingresos WHERE dni = ${dni} AND exito), 0) ORDER BY ingresos.fecha DESC, id DESC LIMIT ${maximo}`
    : await c`SELECT to_char(fecha, 'YYYY-MM-DD"T"HH24:MI:SS') AS fecha FROM ingresos WHERE NOT exito
        ORDER BY ingresos.fecha DESC, id DESC LIMIT ${maximo}`;
  if (f.length < maximo) return false;
  const ultimo = milis(f[0].fecha), primero = milis(f[f.length - 1].fecha);
  return ultimo - primero <= BLOQUEO && Date.now() - ultimo < BLOQUEO;
}

async function ingresar(d: Fila) {
  const dni = String(d.dni ?? "").trim();
  if (!/^[0-9]{8}$/.test(dni)) throw new Fallo(400, DNI_LARGO);
  const pide = (await parametros()).pedir_codigo_empresa === "Sí";
  const r = await sql.begin(async (c) => {
    if (await bloqueado(c, MAX_INTENTOS, dni) || await bloqueado(c, MAX_FALLIDOS_TOTAL)) return { bloqueado: true };
    let [i] = await c`SELECT n.id, n.nombre, n.puesto, n.empresa_id, m.nombre AS empresa, m.codigo FROM inspectores n
      JOIN empresas m ON m.id = n.empresa_id WHERE n.dni = ${dni} AND n.activo AND m.activo` as Fila[];
    if (i && pide) {
      const bueno = String(i.codigo ?? "").trim().toUpperCase(), dado = String(d.codigo ?? "").trim().toUpperCase();
      if (!bueno || bueno !== dado) i = undefined as unknown as Fila;
    }
    await c`INSERT INTO ingresos (fecha, dni, exito) VALUES (${lima()}::text::timestamp, ${dni}, ${!!i})`;
    return { i };
  }) as Fila;
  if (r.bloqueado) throw new Fallo(429, DEMASIADOS);
  if (!r.i) throw new Fallo(403, pide ? CODIGO_NO_COINCIDE : DNI_NO_REGISTRADO, { pide_codigo: pide });
  const sesion = crypto.randomUUID() + crypto.randomUUID();
  await sql`DELETE FROM sesiones_movil WHERE vence < ${lima()}::text::timestamp`;
  await sql`INSERT INTO sesiones_movil (clave_hash, inspector_id, creada, vence)
    VALUES (${await huella(sesion)}, ${r.i.id}, ${lima()}::text::timestamp, ${lima(Date.now() + DIAS_SESION * 86400_000)}::text::timestamp)`;
  const { id, nombre, puesto, empresa } = r.i;
  return { sesion, inspector: { id, nombre, puesto, empresa } };
}

async function quien(req: Request): Promise<Fila> {
  const [i] = await sql`SELECT n.id, n.nombre, n.puesto, n.empresa_id, m.nombre AS empresa FROM sesiones_movil s
    JOIN inspectores n ON n.id = s.inspector_id JOIN empresas m ON m.id = n.empresa_id
    WHERE s.clave_hash = ${await huella(req.headers.get("x-sesion") ?? "")} AND s.vence > ${lima()}::text::timestamp
      AND n.activo AND m.activo`;
  if (!i) throw new Fallo(401, "Vuelve a ingresar con tu DNI.");
  return i;
}

// ---------- descarga ----------
/** Las OT de esta semana y de la siguiente (reglas.SQL_SEMANA), con el checklist de cada equipo. */
async function datos(i: Fila) {
  const hoy = lima().slice(0, 10), d = new Date(hoy + "T00:00:00Z");
  const lunes = d.getTime() - ((d.getUTCDay() + 6) % 7) * 86400_000;
  const dia = (n: number) => new Date(lunes + n * 86400_000).toISOString().slice(0, 10);
  const inspecciones = await sql`
    SELECT i.id, i.estado, i.fecha_limite, i.iniciada IS NOT NULL AS borrador, i.equipo_id, o.numero AS ot, e.codigo,
      e.nombre AS equipo, p.nombre AS modelo, COALESCE(o.ubicacion, e.ubicacion) AS ubicacion, a.nombre AS inicio, n.nombre AS envio
    FROM inspecciones i JOIN equipos e ON e.id = i.equipo_id JOIN plantillas p ON p.id = e.plantilla_id
    LEFT JOIN ots o ON o.id = i.ot_id LEFT JOIN inspectores a ON a.id = i.iniciada_por LEFT JOIN inspectores n ON n.id = i.inspector_id
    WHERE i.empresa_id = ${i.empresa_id} AND i.fecha_limite < ${dia(14)}
      AND (i.fecha_limite >= ${dia(0)} OR i.estado = 'Pendiente' OR i.realizada >= ${dia(0)}::text::timestamp)
    ORDER BY CASE WHEN i.estado = 'Pendiente' THEN 0 ELSE 1 END, i.fecha_limite, i.id`;
  const equipos = [...new Set(inspecciones.filter((x) => x.estado === "Pendiente").map((x) => x.equipo_id))];
  const tareas: Record<string, Fila[]> = {};
  if (equipos.length) {
    for (const t of await sql`SELECT e.id AS equipo_id, t.id AS tarea_id, t.orden, t.descripcion FROM tareas t
        JOIN equipos e ON e.plantilla_id = t.plantilla_id WHERE t.activo AND e.id IN ${sql(equipos)} ORDER BY t.orden, t.id`) {
      (tareas[t.equipo_id] ??= []).push({ tarea_id: t.tarea_id, orden: t.orden, descripcion: t.descripcion });
    }
  }
  const p = await parametros();
  return {
    inspector: { id: i.id, nombre: i.nombre, puesto: i.puesto, empresa: i.empresa }, inspecciones, tareas, actualizado: lima(),
    parametros: { max_fotos: +(p.max_fotos_prueba ?? 5), amarillo: +(p.corte_amarillo ?? 50), verde: +(p.corte_verde ?? 90) },
  };
}

// ---------- fotos ----------
function claveSecreta() {
  try {
    const k = JSON.parse(env("SUPABASE_SECRET_KEYS"));
    if (k.default) return String(k.default);
  } catch { /* proyecto sin claves nuevas */ }
  return env("SUPABASE_SERVICE_ROLE_KEY");
}

function almacen(ruta: string, init: RequestInit) {
  const clave = claveSecreta(), h = new Headers(init.headers);
  h.set("apikey", clave);
  if (clave.startsWith("ey")) h.set("authorization", `Bearer ${clave}`); // las claves nuevas no son JWT
  return fetch(`${env("SUPABASE_URL")}/storage/v1/object/${ruta}`, { ...init, headers: h });
}

const carpeta = (i: Fila, envio: string) => `movil/${i.id}/${envio}`;

async function foto(req: Request, i: Fila) {
  const envio = req.headers.get("x-envio") ?? "", id = req.headers.get("x-foto") ?? "";
  if (!UUID.test(envio) || !UUID.test(id)) throw new Fallo(400, "Foto sin identificar.");
  if (+(req.headers.get("content-length") ?? 0) > MAX_FOTO) throw new Fallo(413, "La foto es demasiado grande.");
  const b = new Uint8Array(await req.arrayBuffer());
  if (b.length > MAX_FOTO || b[0] !== 0xff || b[1] !== 0xd8) throw new Fallo(400, "La foto no es válida.");
  const [ya] = await sql`SELECT 1 FROM envios_movil WHERE id = ${envio}`; // lo ya recibido no se cambia
  if (!ya) {
    const r = await almacen(`${CUBO}/${carpeta(i, envio)}/${id}.jpg`, {
      method: "POST", body: b, headers: { "content-type": "image/jpeg", "x-upsert": "true" } });
    await r.body?.cancel();
    if (!r.ok) throw new Error(`almacén ${r.status}`);
  }
  return { ok: true };
}

async function fotosSubidas(i: Fila, envio: string) {
  const r = await almacen(`list/${CUBO}`, {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ prefix: carpeta(i, envio), limit: 1000 }) });
  if (!r.ok) throw new Error(`almacén ${r.status}`);
  return new Set((await r.json()).map((x: Fila) => x.name));
}

// ---------- recepción ----------
const texto = (v: unknown, n: number) => String(v ?? "").trim().slice(0, n) || null;

/** Una fecha del celular; si su reloj está adelantado o es de hace mucho, se usa la del servidor. */
function fecha(v: unknown, dias = 60) {
  const t = /^\d{4}-\d\d-\d\dT\d\d:\d\d(:\d\d)?$/.test(String(v)) ? milis(String(v).padEnd(19, ":00")) : NaN;
  return t <= Date.now() && t > Date.now() - dias * 86400_000 ? lima(t) : lima();
}

function medida(v: unknown) {
  if (v === null || v === undefined || v === "") return null;
  const n = Number(v);
  if (!Number.isFinite(n) || n < 0) throw new Fallo(400, "El horómetro y el kilometraje no pueden ser negativos.");
  return n;
}

function revisar(d: Fila) {
  if (!UUID.test(String(d.envio)) || !Number.isInteger(d.inspeccion_id) || !Array.isArray(d.tareas) || !Array.isArray(d.fotos)) {
    throw new Fallo(400, "El registro llegó incompleto.");
  }
  const tareas = d.tareas.slice(0, 1000).map((t: Fila) => {
    if (!Number.isInteger(t.tarea_id) || !["Conforme", "Disconforme"].includes(t.resultado)) throw new Fallo(400, "Hay tareas por responder.");
    return { tarea_id: t.tarea_id, orden: Number.isInteger(t.orden) ? t.orden : 0, descripcion: texto(t.descripcion, 2000) ?? "-",
      resultado: t.resultado, comentario: t.resultado === "Disconforme" ? texto(t.comentario, 500) : null };
  });
  const fotos = d.fotos.slice(0, 1000).map((f: Fila) => {
    if (!UUID.test(String(f.id)) || !["Cámara", "Galería"].includes(f.origen)) throw new Fallo(400, "Hay una foto que no es válida.");
    return { id: f.id, tarea_id: f.tarea_id ?? null, origen: f.origen, fecha: fecha(f.fecha, 3650) };
  });
  const ids = new Set(tareas.map((t: Fila) => t.tarea_id)), con = new Set(fotos.map((f: Fila) => f.tarea_id));
  if (!tareas.length || ids.size !== tareas.length) throw new Fallo(400, "El checklist llegó incompleto.");
  if (tareas.some((t: Fila) => t.resultado === "Disconforme" && !con.has(t.tarea_id))) throw new Fallo(400, "Hay tareas disconformes sin foto.");
  if (fotos.some((f: Fila) => f.tarea_id !== null && !ids.has(f.tarea_id))) throw new Fallo(400, "Hay una foto que no es válida.");
  const prueba = fotos.filter((f: Fila) => f.tarea_id === null).length;
  if (prueba < 1 || prueba > 20) throw new Fallo(400, "Falta la foto de prueba de la inspección.");
  const pedidos = (Array.isArray(d.pedidos) ? d.pedidos : []).slice(0, 200).map((p: Fila) => {
    const material = texto(p.material, 150), cantidad = Number(p.cantidad);
    if (!material || !(cantidad > 0) || !Number.isFinite(cantidad)) throw new Fallo(400, "Hay un pedido incompleto.");
    return { codigo: texto(p.codigo, 40), material, cantidad, creado: fecha(p.creado) };
  });
  return { tareas, fotos, pedidos, horometro: medida(d.horometro), kilometraje: medida(d.kilometraje),
    iniciada: fecha(d.iniciada), terminada: fecha(d.terminada), ot: texto(d.ot, 20), codigo: texto(d.codigo, 40) };
}

const MENSAJES: Record<string, string> = {
  "Registrado": "Inspección registrada.",
  "Repetido": "Otra persona ya había enviado esta OT. Tu registro quedó guardado para que el administrador lo revise.",
  "No disponible": "Esta OT cambió o se anuló. Tu registro quedó guardado para que el administrador lo revise.",
};

/** Guarda el registro una sola vez, aunque el celular lo repita por no haber recibido la respuesta. */
async function enviar(d: Fila, i: Fila) {
  const r = revisar(d), envio = String(d.envio);
  const previo = async (c: postgres.Sql | postgres.TransactionSql) => {
    const [x] = await c`SELECT estado, inspector_id FROM envios_movil WHERE id = ${envio}`;
    if (x && x.inspector_id !== i.id) throw new Fallo(403, "Este registro es de otra persona.");
    return x && { estado: x.estado, mensaje: MENSAJES[x.estado] };
  };
  const ya = await previo(sql);
  if (ya) return ya;
  const subidas = await fotosSubidas(i, envio);
  const faltan = r.fotos.filter((f: Fila) => !subidas.has(`${f.id}.jpg`)).map((f: Fila) => f.id);
  if (faltan.length) throw new Fallo(409, "Faltan fotos por subir.", { faltan });
  const ruta = (f: Fila) => `${carpeta(i, envio)}/${f.id}.jpg`;
  try {
    return await sql.begin(async (c) => {
      const [f] = await c`SELECT i.*, e.codigo FROM inspecciones i JOIN equipos e ON e.id = i.equipo_id
        WHERE i.id = ${d.inspeccion_id} AND i.empresa_id = ${i.empresa_id} FOR UPDATE OF i`;
      const antes = await previo(c); // dos envíos iguales a la vez: el segundo espera arriba y termina aquí
      if (antes) return antes;
      const conocidas = f ? await c`SELECT t.id FROM tareas t JOIN equipos e ON e.plantilla_id = t.plantilla_id WHERE e.id = ${f.equipo_id}` : [];
      const validas = new Set(conocidas.map((t) => t.id));
      const suya = f && f.equipo_id === d.equipo_id && r.tareas.every((t: Fila) => validas.has(t.tarea_id));
      const estado = !suya ? "No disponible" : f.estado === "Pendiente" ? "Registrado" : "Repetido";
      if (estado === "Registrado") {
        await guardarBorrador(c, f);
        for (const t of r.tareas) {
          await c`INSERT INTO resultados (inspeccion_id, tarea_id, orden, descripcion, resultado, comentario)
            VALUES (${f.id}, ${t.tarea_id}, ${t.orden}, ${t.descripcion}, ${t.resultado}, ${t.comentario})`;
        }
        for (const x of r.fotos) {
          await c`INSERT INTO evidencias (inspeccion_id, tarea_id, ruta, origen, fecha_foto, subida)
            VALUES (${f.id}, ${x.tarea_id}, ${ruta(x)}, ${x.origen}, ${x.fecha}::text::timestamp, ${lima()}::text::timestamp)`;
        }
        for (const p of r.pedidos) {
          await c`INSERT INTO pedidos (inspeccion_id, codigo, material, cantidad, pedido_por, creado)
            VALUES (${f.id}, ${p.codigo}, ${p.material}, ${p.cantidad}, ${i.id}, ${p.creado}::text::timestamp)`;
        }
        await c`UPDATE inspecciones SET estado = 'Realizada', iniciada = ${r.iniciada}::text::timestamp, iniciada_por = ${i.id},
          realizada = ${r.terminada}::text::timestamp, inspector_id = ${i.id}, horometro = ${r.horometro}, kilometraje = ${r.kilometraje}
          WHERE id = ${f.id}`;
      }
      const contenido = estado === "Registrado" ? null : JSON.stringify({ ...r, fotos: r.fotos.map((x: Fila) => ({ ...x, ruta: ruta(x) })) });
      await c`INSERT INTO envios_movil (id, inspeccion_id, inspector_id, recibido, estado, contenido, revisado)
        VALUES (${envio}, ${suya ? f.id : null}, ${i.id}, ${lima()}::text::timestamp, ${estado}, ${contenido}, false)`;
      return { estado, mensaje: MENSAJES[estado] };
    });
  } catch (e) {
    if ((e as Fila).code === "23505") {
      const x = await previo(sql);
      if (x) return x;
    }
    throw e;
  }
}

/** Si había un borrador hecho con internet, se guarda para revisarlo y deja su lugar a la inspección terminada. */
async function guardarBorrador(c: postgres.TransactionSql, f: Fila) {
  if (!f.iniciada) return;
  const de = f.id;
  const tareas = await c`SELECT tarea_id, orden, descripcion, resultado, comentario FROM resultados WHERE inspeccion_id = ${de} ORDER BY orden, id`;
  const fotos = await c`SELECT id, tarea_id, ruta, origen, to_char(fecha_foto, 'YYYY-MM-DD"T"HH24:MI:SS') AS fecha FROM evidencias WHERE inspeccion_id = ${de}`;
  const pedidos = await c`SELECT codigo, material, cantidad, to_char(creado, 'YYYY-MM-DD"T"HH24:MI:SS') AS creado FROM pedidos WHERE inspeccion_id = ${de}`;
  if (f.iniciada_por && (tareas.some((t) => t.resultado) || fotos.length || pedidos.length || f.horometro !== null || f.kilometraje !== null)) {
    const [o] = await c`SELECT numero FROM ots WHERE id = ${f.ot_id}`;
    await c`INSERT INTO envios_movil (id, inspeccion_id, inspector_id, recibido, estado, contenido, revisado)
      VALUES (${crypto.randomUUID()}, ${de}, ${f.iniciada_por}, ${lima()}::text::timestamp, 'Borrador', ${JSON.stringify({
        tareas, fotos, pedidos, horometro: f.horometro, kilometraje: f.kilometraje, ot: o?.numero ?? null, codigo: f.codigo })}, false)`;
  }
  await c`DELETE FROM evidencias WHERE inspeccion_id = ${de}`;
  await c`DELETE FROM pedidos WHERE inspeccion_id = ${de}`;
  await c`DELETE FROM resultados WHERE inspeccion_id = ${de}`;
}

async function atender(req: Request): Promise<Response> {
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: CORS });
  try {
    if (req.method !== "POST") throw new Fallo(405, "Método no admitido.");
    const accion = new URL(req.url).searchParams.get("accion");
    const cuerpo = async () => {
      try {
        const x = await req.json();
        if (x && typeof x === "object") return x as Fila;
      } catch { /* se informa abajo */ }
      throw new Fallo(400, "El registro llegó incompleto.");
    };
    if (accion === "ingresar") return responder(await ingresar(await cuerpo()));
    const i = await quien(req);
    if (accion === "datos") return responder(await datos(i));
    if (accion === "foto") return responder(await foto(req, i));
    if (accion === "enviar") return responder(await enviar(await cuerpo(), i));
    throw new Fallo(404, "Acción desconocida.");
  } catch (e) {
    if (e instanceof Fallo) return responder({ error: e.message, ...e.extra }, e.estado);
    console.error(e);
    return responder({ error: "El servicio no está disponible. Se volverá a intentar." }, 503);
  }
}

Deno.serve({ port: +(env("PUERTO") || 8000) }, atender);
