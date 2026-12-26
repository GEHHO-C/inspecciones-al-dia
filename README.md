# Inspecciones al día

App web (Streamlit) para que inspectores de empresas contratistas registren inspecciones de equipos desde el celular.

**Avance:** etapas 1 a 6 de 7. Falta publicarla y hacer el piloto.

## Probar en la PC
```
pip install -r requirements.txt
streamlit run app.py
```
Sin configurar nada usa SQLite en `data/inspecciones.db`, guarda las fotos en `data/fotos/` y carga los datos ficticios
de `seed/`. Inspector de prueba: DNI `01234567`. Administrador: `admin@prueba.local`, clave `prueba123`.

## Cargar datos (Administración)
Empresas, inspectores, equipos, modelos y tareas se editan en tablas, donde también se pueden pegar celdas de Excel.
Además se cargan desde un archivo `.xlsx`; cada pestaña ofrece un ejemplo para descargar.

| Archivo | Columnas | Qué hace |
|---|---|---|
| Empresas | nombre, ruc, codigo, activo | Agrega, o actualiza si el nombre existe |
| Inspectores | dni, nombre, puesto, empresa, activo | Agrega, o actualiza si el DNI existe |
| Equipos | codigo, nombre, unidad, ubicacion, empresa, modelo, activo | Agrega, o actualiza si el código existe |
| Checklist por modelo | modelo, orden, descripcion | Reemplaza el checklist de cada modelo del archivo; crea los que falten |
| Checklist de un equipo | orden, descripcion | Crea o reemplaza el checklist propio de ese equipo |

### Programa semanal de OT
Se sube el Excel del programa tal como está y se elige la hoja de la semana. Se reconoce la tabla por sus títulos (E.E.
Encargada, Equipo, OT, FECHA, Unidad, Ubicación), esté donde esté. La hoja DATOS sirve de maestro de equipos.

- Una OT es la inspección de un equipo y pertenece a la empresa encargada. Todos sus trabajadores la ven, cualquiera la
  inicia, la continúa o la envía, y comparten el avance. Queda registrado quién la inició y quién la envió.
- El avance es semanal, de lunes a domingo. Las pendientes de semanas anteriores siguen contando hasta que se realizan.
- Si la misma OT aparece con otra fecha, su inspección se mueve sin duplicarse y conserva lo respondido. Una realizada no
  cambia. Con respuestas guardadas no se puede cambiar el equipo ni la empresa.
- No se cargan las filas que dicen EJECUTADO ni las que no tienen número de OT.

### Pedidos de materiales
En el checklist se pueden anotar los materiales que hacen falta: código SAP o número de parte (opcional), nombre y cantidad.
No son obligatorios para enviar. Administración los reúne en la pestaña Pedidos, con su OT, equipo y empresa, y se
descargan en Excel.

En la base, los modelos son la tabla `plantillas`.
Las columnas opcionales que no vengan en el archivo conservan el valor que ya tenían.
Si una fila tiene un error, no se guarda ninguna y se indica qué corregir. El DNI va en formato Texto.

### Accesos
En la pestaña Accesos un administrador agrega a otras personas con su correo. **Administrador** puede todo; **Consulta** solo
ve y descarga las OT, los resultados y los pedidos. La app crea una clave temporal, que se muestra una vez y se cambia en el
primer ingreso. Siempre queda al menos un administrador activo. El permiso se comprueba también al guardar.

## App del celular (sin internet)
`movil/` es una app web instalable para los inspectores. Guarda las OT, respuestas y fotos en el celular, y las envía a
`supabase/functions/movil` cuando hay internet. Usa la misma base y el mismo bucket que Streamlit.

- El primer ingreso y la descarga de las OT necesitan internet. Se descargan las de la semana y las de la siguiente.
- Cada registro lleva un identificador del celular: si se reenvía, no se duplica.
- Si dos hacen la misma OT, vale la primera que llega. La otra, y las de OT que cambiaron, quedan en Resultados, en
  «Registros de celulares por revisar».
- Después de cambiar algo en `movil/`, ejecute `python herramientas/sellar_movil.py` para que los celulares se actualicen.

Para publicarla: (1) cree en Supabase la Edge Function `movil` con `supabase/functions/movil/index.ts` y desactive la
verificación de JWT, porque la función comprueba su propia sesión; (2) publique la carpeta `movil/` como sitio estático.
La dirección del servicio está en `movil/datos.js` y en `movil/_headers`.

## Estructura
```
app.py                navegación y estilos
core/db.py            tablas, conexión, protección (RLS) y datos iniciales
core/auth.py          ingreso con DNI y del administrador
core/reglas.py        inspecciones de la semana, avance, semáforo, etiquetas y faltantes
core/borrador.py      iniciar, guardar respuestas y fotos, descartar y enviar
core/fotos.py         fecha, tamaño y texto sobre la foto
core/almacen.py       bucket de Supabase o carpeta local
core/administrar.py   tablas editables, cargas desde Excel, programa de OT y resultados
core/accesos.py       administradores y personas de consulta
core/vista.py         piezas de pantalla compartidas
movil/                app del celular (sin internet)
supabase/functions/   servicio que recibe lo registrado en los celulares
paginas/              portada, bienvenida, checklist, conformidad y administracion
```
El logo y las fotos de fondo están en `assets/`; los colores, en `.streamlit/config.toml` y `assets/estilo.css`.

## Publicar
En Postgres no se cargan datos de prueba. El primer administrador sale de `[admin]` en Secrets y debe cambiar su clave al
entrar. Las fotos necesitan `[storage]` (ver `.streamlit/secrets.toml.example`).

## Pruebas
```
pip install pytest
pytest
```
La app del celular se prueba con Deno (variable `DENO` o en el PATH) y Postgres. Para probar también en Postgres, defina `PRUEBA_PG_URL` con una base local desechable: las pruebas borran su contenido.
