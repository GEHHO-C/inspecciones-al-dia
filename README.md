# Inspecciones al día

App web (Streamlit) para que inspectores de empresas contratistas registren inspecciones de equipos desde el celular.

**Avance:** etapa 2 de 7 (base de datos y reglas). Todavía no hay pantallas.

## Base de datos
- `core/db.py`: 11 tablas, conexión, parámetros iniciales y protección (RLS).
- Sin configurar nada usa SQLite en `data/inspecciones.db`, con los datos ficticios de `seed/` y el administrador
  `admin@prueba.local` / `prueba123`.
- En Postgres no se cargan datos de prueba. El primer administrador sale de `[admin]` en Secrets
  (ver `.streamlit/secrets.toml.example`).

## Reglas
`core/reglas.py`: inspecciones que cuentan en el mes, avance, semáforo, etiquetas y faltantes para enviar.

## Pruebas
```
pip install -r requirements.txt pytest
pytest
```
Para probar también en Postgres, defina `PRUEBA_PG_URL` con una base local desechable: las pruebas borran su contenido.
