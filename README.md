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
| OT de la semana | ot, equipo, fecha_limite, dni, descripcion | Agrega, o actualiza si la OT existe para ese equipo |
| Checklist de un equipo | orden, descripcion | Crea o reemplaza el checklist propio de ese equipo |

Cada OT con trabajador crea una inspección con el checklist del modelo del equipo; sin trabajador, queda en espera. Si se
corrige la OT, su inspección pendiente cambia también. Con borrador solo se puede cambiar la fecha o la descripción, y una
realizada no cambia.

En la base, los modelos son la tabla `plantillas`.
Las columnas opcionales que no vengan en el archivo conservan el valor que ya tenían.
Si una fila tiene un error, no se guarda ninguna y se indica qué corregir. El DNI va en formato Texto.

## Estructura
```
app.py                navegación y estilos
core/db.py            tablas, conexión, protección (RLS) y datos iniciales
core/auth.py          ingreso con DNI y del administrador
core/reglas.py        inspecciones del mes, avance, semáforo, etiquetas y faltantes
core/borrador.py      iniciar, guardar respuestas y fotos, descartar y enviar
core/fotos.py         fecha, tamaño y texto sobre la foto
core/almacen.py       bucket de Supabase o carpeta local
core/administrar.py   tablas editables, cargas desde Excel, asignaciones y resultados
core/vista.py         piezas de pantalla compartidas
paginas/              portada, bienvenida, checklist, conformidad y administracion
```
Para mostrar un logo en la portada, guárdelo como `assets/logo.png`.

## Publicar
En Postgres no se cargan datos de prueba. El primer administrador sale de `[admin]` en Secrets y debe cambiar su clave al
entrar. Las fotos necesitan `[storage]` (ver `.streamlit/secrets.toml.example`).

## Pruebas
```
pip install pytest
pytest
```
Para probar también en Postgres, defina `PRUEBA_PG_URL` con una base local desechable: las pruebas borran su contenido.
