/* Guarda la app en el celular para abrirla sin internet y envía lo pendiente cuando vuelve la señal. */
"use strict";
importScripts("datos.js");
const VERSION = "88a40efa3859";  // la pone herramientas/sellar_movil.py; al cambiar, los celulares descargan la versión nueva
const ARCHIVOS = ["/", "estilo.css", "datos.js", "fotos.js", "app.js", "manifest.json", "logo.png", "fondo.webp",
  "icono-192.png", "icono-512.png"];

self.addEventListener("install", (e) => e.waitUntil((async () => {
  const c = await caches.open(VERSION);
  await c.addAll(ARCHIVOS.map((a) => new Request(a, { cache: "reload" })));
  await self.skipWaiting();
})()));
self.addEventListener("activate", (e) => e.waitUntil((async () => {
  for (const k of await caches.keys()) if (k !== VERSION) await caches.delete(k);
  await self.clients.claim();
})()));
self.addEventListener("fetch", (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== "GET" || u.origin !== location.origin) return;
  e.respondWith((async () => (await caches.match(e.request.mode === "navigate" ? "/" : e.request, { ignoreSearch: true }))
    ?? fetch(e.request))());
});
self.addEventListener("sync", (e) => { if (e.tag === "enviar") e.waitUntil(enviarTodo()); });
