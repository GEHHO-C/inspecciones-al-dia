/* Lo mismo que core/fotos.py: endereza, reduce a 1600 px y escribe equipo, fecha y origen sobre la foto. */
"use strict";
const LADO = 1600;

/** Fecha en que se tomó, según el archivo JPEG (EXIF DateTimeOriginal), o null. */
function fechaExif(buffer) {
  try {
    const v = new DataView(buffer);
    if (v.getUint16(0) !== 0xffd8) return null;
    for (let p = 2; p < v.byteLength - 4;) {
      const marca = v.getUint16(p), largo = v.getUint16(p + 2);
      if (marca === 0xffe1 && v.getUint32(p + 4) === 0x45786966) return leerExif(v, p + 10);
      if ((marca & 0xff00) !== 0xff00 || marca === 0xffda) return null;
      p += 2 + largo;
    }
  } catch { /* archivo cortado o con datos raros: se trata como sin fecha */ }
  return null;
}

function leerExif(v, t) {
  const le = v.getUint16(t) === 0x4949;
  const buscar = (dir, etiqueta) => {
    for (let n = v.getUint16(dir, le), i = 0; i < n; i++) {
      const e = dir + 2 + i * 12;
      if (v.getUint16(e, le) === etiqueta) return v.getUint32(e + 8, le);
    }
    return null;
  };
  const sub = buscar(t + v.getUint32(t + 4, le), 0x8769);
  const donde = sub === null ? null : buscar(t + sub, 0x9003);
  if (donde === null) return null;
  let s = "";
  for (let i = 0; i < 19; i++) s += String.fromCharCode(v.getUint8(t + donde + i));
  const m = s.match(/^(\d{4}):(\d\d):(\d\d) (\d\d:\d\d:\d\d)$/);
  const iso = m && `${m[1]}-${m[2]}-${m[3]}T${m[4]}`;
  return iso && !isNaN(Date.parse(iso)) ? iso : null;
}

const fechaLarga = (iso) => `${iso.slice(8, 10)}/${iso.slice(5, 7)}/${iso.slice(0, 4)} ${iso.slice(11, 16)}`;

async function abrirImagen(archivo) {
  const url = URL.createObjectURL(archivo);
  try {
    const img = new Image();
    img.src = url;  // los navegadores actuales ya la enderezan según su EXIF
    await img.decode();
    return img;
  } catch {
    throw new Error("No se pudo abrir la foto. Prueba con otra en formato JPG o PNG.");
  } finally { URL.revokeObjectURL(url); }
}

async function prepararFoto(archivo, codigo, fecha, origen) {
  const img = await abrirImagen(archivo), k = Math.min(1, LADO / Math.max(img.naturalWidth, img.naturalHeight));
  const c = document.createElement("canvas"), g = c.getContext("2d");
  c.width = Math.round(img.naturalWidth * k);
  c.height = Math.round(img.naturalHeight * k);
  g.fillStyle = "#fff";
  g.fillRect(0, 0, c.width, c.height);
  g.drawImage(img, 0, 0, c.width, c.height);
  const tam = Math.max(16, Math.floor(c.width / 40));
  g.fillStyle = "#000";
  g.fillRect(0, c.height - 2 * tam, c.width, 2 * tam);
  g.fillStyle = "#fff";
  g.font = `${tam}px sans-serif`;
  g.textBaseline = "middle";
  g.fillText(`${codigo} | ${fechaLarga(fecha)} | ${origen}`, tam / 2, c.height - tam, c.width - tam);
  const blob = await new Promise((r) => c.toBlob(r, "image/jpeg", .8));
  c.width = c.height = 0;  // libera la memoria en iPhone
  if (!blob) throw new Error("El celular no pudo preparar la foto. Cierra otras apps y vuelve a intentarlo.");
  return blob.arrayBuffer();
}
