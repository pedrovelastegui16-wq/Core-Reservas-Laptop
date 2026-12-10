# Demo temporal: Render + Vercel

El backend Django y una base PostgreSQL nueva se publican en Render. El frontend React
se publica en Vercel. Tu PostgreSQL local conserva sus datos; la demo crea datos ficticios.
No necesitas comprar un dominio. El despliegue todavía debe hacerse desde tus cuentas.

## 1. Subir los cambios a GitHub

Desde la raíz del proyecto, revisa `git status` y el diff. Sube los archivos de despliegue
y sus pruebas con un commit y un push a tu repositorio habitual. No subas `.env`,
contraseñas, entornos virtuales, `node_modules` ni `staticfiles`.

## 2. Publicar Django y PostgreSQL en Render

1. Entra en <https://dashboard.render.com/> e inicia sesión con GitHub.
2. Selecciona **New > Blueprint** y conecta el repositorio de este proyecto.
3. Selecciona la rama donde subiste los cambios y el archivo `render.yaml` de la raíz.
4. Revisa que **reservas-demo-db** y **reservas-demo-api** indiquen el plan **Free**.
   Si ya tienes una base gratuita en ese workspace, Render solo permite una; no borres
   una base existente para sustituirla sin revisar qué contiene.
5. Completa estas variables privadas cuando las solicite Render:

   | Variable | Qué escribir |
   | --- | --- |
   | `DEPLOY_ADMIN_USERNAME` | Usuario nuevo para administrar la demo, por ejemplo `admin_demo` |
   | `DEPLOY_ADMIN_EMAIL` | Tu correo para esa cuenta |
   | `DEPLOY_ADMIN_PASSWORD` | Una contraseña nueva y fuerte para el administrador |
   | `DEMO_PASSWORD` | Otra contraseña fuerte, compartida por los ocho clientes ficticios |

   Usa contraseñas de al menos 12 caracteres, mezclando letras, números y símbolos.
   No uses contraseñas de tus cuentas personales. Django también valida que no sean comunes.
6. Crea el Blueprint y espera hasta que el servicio web indique **Live**.
7. Copia la URL que Render le asignó al backend. No supongas que tendrá exactamente el
   nombre del ejemplo: Render puede añadir un sufijo.
8. Abre `https://TU-BACKEND.onrender.com/health/`. Debe mostrar `{"status":"ok"}`.
9. Abre `https://TU-BACKEND.onrender.com/admin/` e ingresa con tu administrador nuevo.

El build instala dependencias, recoge los archivos del administrador, aplica migraciones
y ejecuta `preparar_despliegue`. Las reglas iniciales se crean mediante las migraciones
existentes. Después se crean campañas, clientes, reservas, encuestas y beneficios demo.
Si falla, revisa **Logs** en Render; no copies contraseñas ni URLs de conexión al compartirlos.

Un nuevo despliegue conserva las cuentas, sus contraseñas y la actividad existente.
Cambiar `DEPLOY_ADMIN_PASSWORD` o `DEMO_PASSWORD` después de la creación **no** restablece
contraseñas. Para cambiarlas usa la administración de usuarios. Una carga demo parcial
detiene el build para evitar duplicaciones.

## 3. Publicar React en Vercel

1. Entra en <https://vercel.com/new> e importa el mismo repositorio.
2. Selecciona el plan gratuito personal **Hobby** para esta demo académica.
3. Configura **Root Directory** como `frontend` y **Framework Preset** como **Vite**.
4. Conserva **Build Command** `npm run build` y **Output Directory** `dist`.
   El proyecto indica Node.js 24 en `package.json`.
5. Añade la variable de entorno para **Production**:

   ```text
   VITE_API_URL=https://TU-BACKEND.onrender.com/api
   ```

   Sustituye el dominio por la URL real de Render. Debe terminar en `/api`.
   Las variables `VITE_` son públicas: no pongas contraseñas ni `DATABASE_URL` aquí.
6. Pulsa **Deploy** y copia el dominio estable de producción que termine en `.vercel.app`.
   Usa ese dominio para la prueba, no el enlace particular de un preview.

## 4. Conectar los dos servicios

En Render abre **reservas-demo-api > Environment** y añade:

```text
FRONTEND_ORIGINS=https://TU-FRONTEND.vercel.app
```

Sin `/` al final y sin rutas adicionales. Guarda y vuelve a desplegar el backend.
`RENDER_EXTERNAL_HOSTNAME` permite automáticamente el host del backend y el origen de
su administrador. No necesitas poner comodines en `ALLOWED_HOSTS` ni desactivar CSRF.
Si cambias `VITE_API_URL` en Vercel, vuelve a desplegar el frontend: Vite la fija al compilar.

## 5. Comprobar antes de la prueba

- Entra al frontend con `demo_camila` y la contraseña de `DEMO_PASSWORD`: tiene encuestas pendientes.
- `demo_mateo` y `demo_luciana` tienen historial listo para actualizar beneficios.
- `demo_valentina` y `demo_santiago` tienen beneficios disponibles.
- `demo_daniel` tiene una promoción utilizada en una reserva futura.
- `demo_isabella` tiene respuestas relacionadas con horario y una mala experiencia.
- `demo_nicolas` tiene poca actividad para obtener promociones.
- Comprueba catálogo, estadísticas, encuestas, promociones e inicio de sesión en Admin.
- Prueba una reserva futura disponible y su cancelación. Responde la encuesta y actualiza beneficios.
- Recarga una pantalla interna del frontend: `vercel.json` permite abrir rutas de React directamente.
- Abre la URL en una ventana privada u otro equipo para comprobar el acceso del profesor.

Si el frontend aparece pero el login falla por CORS, compara su dominio con `FRONTEND_ORIGINS`.
Si intenta conectarse a `127.0.0.1`, corrige `VITE_API_URL` y despliega otra vez el frontend.

## Duración y límites

Según la [documentación de Render](https://render.com/docs/free), el backend gratuito se
duerme después de 15 minutos sin tráfico y tarda aproximadamente un minuto en despertar.
Abre el backend y el frontend unos minutos antes de mostrar el proyecto.
La base gratuita caduca a los 30 días: alcanza para hoy y mañana, pero no es un respaldo.
Después del examen puedes eliminar estos dos servicios de Render y el proyecto demo de Vercel
desde sus paneles. Esto no elimina el repositorio ni la base local.

Referencias: [Django en Render](https://render.com/docs/deploy-django),
[Blueprints de Render](https://render.com/docs/blueprint-spec),
[Vite en Vercel](https://vercel.com/docs/frameworks/frontend/vite).
