# SENTIR · Backend (5 APIs orientadas a servicios)

Backend de la aplicación móvil **SENTIR** (gestión de centros de acopio). Está dividido en **cinco APIs**
independientes hechas con **FastAPI**, cada una con **su propia carpeta, sus propias tablas y su propio
despliegue**. Se hablan entre sí solo por HTTP/REST, nunca leyendo las tablas de otra.

Sigue el diseño del documento *«SENTIR — Backend: servicios candidatos, contratos y arquitectura»* y el mismo
estilo de proyecto del ejemplo de adopción de mascotas (FastAPI + Supabase + Render + Swagger).

---

## 1. Arquitectura

```mermaid
flowchart TB
    App["App móvil SENTIR"]
    App --> U["api-usuarios :8001"]
    App --> C["api-centros :8002"]
    App --> D["api-donaciones :8003"]
    App --> E["api-entregas :8004"]
    App --> I["api-inventario :8005"]

    C -->|"¿existe y es admin?"| U
    D -->|"centro · nombres"| C
    D -->|"catálogo de recursos"| I
    D -->|"nombres"| U
    E -->|"centro del admin"| C
    E -->|"recursos · disponible"| I
    E -->|"nombres"| U
    I -->|"centro · admin"| C
    I -->|"totales y movimientos"| D
    I -->|"totales y movimientos"| E
```

| API | Puerto | Es dueña de las tablas | Llama a |
|---|---|---|---|
| **api-usuarios** | 8001 | `usuarios` | — |
| **api-centros** | 8002 | `centros` | Usuarios |
| **api-donaciones** | 8003 | `donaciones`, `donacion_items` | Centros, Inventario, Usuarios |
| **api-entregas** | 8004 | `entregas`, `entrega_items` | Centros, Inventario, Usuarios |
| **api-inventario** | 8005 | `recursos`, `centro_recurso_minimo`, `ajustes_inventario` | Centros, Donaciones, Entregas |

Cada API tiene su propio Swagger en `/docs` con descripción, ejemplos y errores.

### Cómo se identifican las personas y los servicios

* **Personas:** `POST /auth/login` (api-usuarios) devuelve un **token JWT**. Las otras cuatro APIs lo verifican
  con el mismo `JWT_SECRET`, sin llamar a Usuarios. Se envía como `Authorization: Bearer <token>`.
* **Servicios entre sí:** cabecera `X-Service-Key` con una clave compartida (`SERVICE_API_KEY`). Los endpoints
  internos (`/donaciones/resumen`, `/entregas/movimientos`...) solo aceptan esa clave, no tokens de usuarios.

---

## 2. Estructura del repositorio

```
sentir-backend/
├── api-usuarios/       main.py · db.py · claves.py · requirements.txt · .env.example
├── api-centros/        main.py · db.py · clientes.py · ...
├── api-donaciones/     main.py · db.py · clientes.py · ...
├── api-entregas/       main.py · db.py · clientes.py · ...
├── api-inventario/     main.py · db.py · clientes.py · calculos.py · ...
├── _comun/             módulos compartidos (fuente de verdad), ver sección 9
├── database/schema.sql tablas de las 5 APIs para Supabase
├── scripts/            levantar_local.py · demo_flujo.py · sincronizar_comunes.py
├── tests/              test_unitarias.py · test_integracion.py
├── render.yaml         despliegue de las 5 APIs en Render (Blueprint)
└── README.md
```

En cada API: `main.py` (endpoints y esquemas), `db.py` (sus tablas), `clientes.py` (llamadas a otras APIs).

---

## 3. Correrlo en tu computador (sin Supabase, sin internet)

Requisitos: **Python 3.11 o superior**.

```bash
# 1. Instalar dependencias (una sola vez; sirven para las 5 APIs)
pip install -r api-inventario/requirements.txt pytest

# 2. Levantar las 5 APIs en modo memoria
python scripts/levantar_local.py
```

Quedan en línea:

| API | Swagger |
|---|---|
| Usuarios | http://localhost:8001/docs |
| Centros | http://localhost:8002/docs |
| Donaciones | http://localhost:8003/docs |
| Entregas | http://localhost:8004/docs |
| Inventario | http://localhost:8005/docs |


Usa el correo y la contraseña del superadministrador que configuraste mediante las variables de entorno.

Para probar en Swagger: haz `POST /auth/login` en el puerto 8001,
copia el `access_token` y pégalo en el botón **Authorize** de cualquiera de las APIs.

### Probarlo

```bash
python scripts/demo_flujo.py                 # recorre el flujo completo e imprime cada paso (ideal para exponer)
python tests/test_unitarias.py               # lógica sin servidores (también: pytest tests/test_unitarias.py)
pytest tests/test_integracion.py -v          # con las 5 APIs encendidas (también: python tests/test_integracion.py)
```

---

## 4. Poner la base de datos real (Supabase)

1. Crea un proyecto en [supabase.com](https://supabase.com).
2. **SQL Editor → New query**, pega todo `database/schema.sql` y ejecútalo. Crea las 9 tablas y carga el
   catálogo inicial (Arroz, Leche, Jabón, Kits de aseo, Mantas).
3. **Project Settings → API**: copia la **URL** y la llave **`service_role`** (secret).
   Usa la `service_role`, **no** la `anon`; las tablas tienen RLS activado y la `anon` no puede tocarlas.
   Esa llave nunca va en la app móvil ni en GitHub.
4. En cada carpeta `api-*`, copia `.env.example` a `.env` y completa los valores. `JWT_SECRET` y
   `SERVICE_API_KEY` deben ser **iguales en las cinco**.
5. `python scripts/levantar_local.py --supabase`

---

## 5. Desplegar en Render

El archivo `render.yaml` define las cinco APIs (plan gratis).

1. Sube el repositorio a GitHub (el `.gitignore` ya excluye los `.env`).
2. En Render: **New → Blueprint** y elige el repositorio.
3. Render pedirá los valores marcados `sync: false`: `SUPABASE_URL`, `SUPABASE_KEY` (service_role),
   `SUPERADMIN_CORREO` y `SUPERADMIN_CLAVE`. `JWT_SECRET` y `SERVICE_API_KEY` los **genera la API de Usuarios y
   las otras cuatro los copian solas**.
4. Cuando las cinco estén en línea, copia la URL de cada una en las variables `*_API_URL` que dependan de ella
   (por ejemplo `CENTROS_API_URL` en Donaciones, Entregas e Inventario) y haz *Manual Deploy*.
5. Comprueba cada API con `GET /` y las dependencias con `GET /salud` (en Centros, Donaciones, Entregas e Inventario).

> El plan gratis apaga las APIs tras 15 minutos sin uso y tardan ~50 s en despertar. Por eso `HTTP_TIMEOUT`
> vale 60 s. Antes de una exposición, abre las cinco URLs unos minutos antes.

---

## 6. Roles y permisos

| Acción | Donante | Admin del centro | Superadmin | Otra API |
|---|:-:|:-:|:-:|:-:|
| Registrarse / iniciar sesión | ✔ | ✔ | ✔ | |
| Crear admins (`POST /admins`) | | | ✔ | |
| Crear centros, recursos | | | ✔ | |
| Listar / ver centros | ✔ (solo activos) | ✔ | ✔ | ✔ |
| Editar centro | | ✔ solo su centro y solo nombre, dirección, teléfono, correo, horario | ✔ todo | |
| Donar | ✔ | | | |
| Ver donaciones | ✔ las suyas | ✔ las de su centro | ✔ todas | |
| Registrar entregas | | ✔ de su centro | | |
| Ver inventario y faltantes | ✔ | ✔ | ✔ | ✔ |
| Mínimos y ajustes | | ✔ de su centro | | |
| Resumen y actividad del centro | | ✔ de su centro | ✔ | |
| Endpoints internos (`/resumen`, `/movimientos`) | | | | ✔ solo con `X-Service-Key` |

---

## 7. Endpoints

**api-usuarios (8001)**

| Método y ruta | Quién | Qué hace |
|---|---|---|
| `POST /auth/registro` | público | Registra un donante |
| `POST /auth/login` | público | Devuelve el token JWT |
| `POST /admins` | superadmin | Crea un admin de centro |
| `GET /usuarios?rol=` | superadmin | Lista usuarios |
| `GET /usuarios/me` | autenticado | Mi cuenta |
| `GET /usuarios/{id}` | otra API / superadmin | Nombre y rol de un usuario |

**api-centros (8002)**

| Método y ruta | Quién | Qué hace |
|---|---|---|
| `GET /centros?departamento=&estado=&id_admin=` | autenticado | Lista de centros (id, nombre, coordenadas) |
| `GET /centros/{id}` | autenticado | Perfil del centro con el nombre del administrador |
| `POST /centros` | superadmin | Crea un centro y le asigna un admin |
| `PUT /centros/{id}` | superadmin / admin del centro | Edita el centro (el admin, solo algunos campos) |

**api-donaciones (8003)**

| Método y ruta | Quién | Qué hace |
|---|---|---|
| `POST /donaciones` | donante | Registra una donación con uno o varios recursos |
| `GET /donaciones?centro=&donante=&mes=&page=&size=` | donante / admin / superadmin | Lista paginada |
| `GET /donaciones/{id}` | donante dueño / admin del centro / superadmin | Detalle de la recepción |
| `GET /donaciones/resumen?centro=` | otra API | Total donado por recurso |
| `GET /donaciones/movimientos?centro=&mes=` | otra API | Donaciones para el historial |

**api-entregas (8004)**

| Método y ruta | Quién | Qué hace |
|---|---|---|
| `POST /entregas` | admin | Registra una entrega desde su centro (valida el disponible) |
| `GET /entregas?centro=&mes=&page=&size=` | admin / superadmin | Lista paginada |
| `GET /entregas/{id}` | admin del centro / superadmin | Detalle |
| `GET /entregas/resumen?centro=` | otra API | Total entregado por recurso |
| `GET /entregas/movimientos?centro=&mes=` | otra API | Entregas para el historial |

**api-inventario (8005)**

| Método y ruta | Quién | Qué hace |
|---|---|---|
| `GET /recursos?categoria=&q=` · `GET /recursos/{id}` | autenticado / otra API | Catálogo de recursos |
| `POST /recursos` | superadmin | Crea un recurso |
| `GET /centros/{id}/inventario?categoria=&q=&page=&size=` | autenticado / otra API | Existencias: disponible, mínimo, faltante, estado |
| `GET /centros/{id}/faltantes` | autenticado | Recursos por reponer con prioridad |
| `PUT /centros/{id}/minimos` | admin del centro | Define los mínimos |
| `POST /centros/{id}/ajustes` | admin del centro | Ajusta una existencia (y opcionalmente el mínimo) |
| `GET /centros/{id}/resumen?mes=` | admin / superadmin | Cifras de Inicio y Actividad |
| `GET /centros/{id}/actividad?mes=&tipo=&page=&size=` | admin / superadmin | Historial de entradas, salidas y ajustes |

Los errores responden `{"detail": "mensaje"}` (en los `422`, `detail` es una lista con los campos inválidos) con estos códigos: `400` datos inválidos de negocio,
`401` sin token o token inválido, `403` sin permiso, `404` no existe, `409` conflicto (repetido, sin stock,
centro inactivo), `422` formato incorrecto, `503` otra API no responde.

---

## 8. Reglas de negocio importantes

* **Inventario calculado:** `disponible = Σ donaciones − Σ entregas + Σ ajustes`. No se guarda; se calcula al pedirlo.
  Un recurso aparece en el inventario de un centro si tiene alguna donación, entrega, ajuste o mínimo ahí.
* **Estado:** `bajo_minimo` si `disponible < mínimo`; si no, `disponible` (también si no hay mínimo).
* **Prioridad de reposición:** `alta` si el disponible es menos del 50 % del mínimo; `media` entre 50 % y 99 %.
* **Donación:** no tiene estado; al registrarse queda recibida y suma de inmediato. `recibido_por` es el admin del centro.
* **Entrega:** sale del centro del admin, no se puede entregar más de lo disponible (`409`).
* **Ajuste:** el admin envía la **existencia contada** y el servidor guarda la diferencia con signo.
* **Hora:** fecha y hora las pone el servidor en hora de Colombia (UTC−5).
* **Códigos:** `REC-018` y `ENT-025` son el id con formato (`REC-{id:03d}`).
* **Un admin, un centro.** El código del centro (`OC-001`) es único.
* **Cantidades:** enteros mayores que 0.

---

## 9. Código compartido

Cada API se despliega sola (su carpeta es la raíz del servicio en Render), así que no puede importar de otra
carpeta. Por eso cuatro módulos pequeños se **copian idénticos** en cada API:

| Módulo | Para qué |
|---|---|
| `repo.py` | Acceso a datos: Supabase o memoria con la misma interfaz |
| `auth.py` | Crear/verificar JWT, roles y clave entre servicios |
| `servicios_http.py` | Cliente HTTP hacia otras APIs (no está en Usuarios, que no llama a nadie) |
| `utiles.py` | Fecha y hora, paginación, errores de Swagger, validación de ítems |

La fuente de verdad es `_comun/`. Si cambias algo ahí, corre `python scripts/sincronizar_comunes.py`.

---

## 10. Decisiones y diferencias con el documento de diseño

| Tema | Qué se hizo | Por qué |
|---|---|---|
| **API Gateway** | No se construyó; cada API valida el token ella misma | Los requisitos piden 5 APIs. El documento ya dice que cada servicio valida el rol. La app apunta directamente a las 5 URLs, y un gateway se puede poner delante después sin cambiar las APIs |
| **`id_centro` en el JWT** | El token lleva `sub`, `rol` y `nombre`, pero no el centro del admin | Evita que Usuarios dependa de Centros al iniciar sesión. Cada API averigua el centro del admin con `GET /centros?id_admin=` o comparando `id_admin` del centro |
| **Entregas ↔ Inventario** | Entregas pide el disponible a Inventario e Inventario pide los totales a Entregas | Dependencia circular aceptada en el documento: son lecturas y no se llaman en cadena |
| **Nombre del servicio** | Usuarios (antes «Identidad») y Recursos vive dentro de Inventario | Es lo que define el documento actualizado |
| **Tipos de destinatario** | `organizacion_comunitaria`, `familia`, `institucion`, `persona_natural`, `otro` | El documento solo muestra un ejemplo; la lista es un supuesto |
| **Mínimos** | Hay dos caminos: `PUT /minimos` (varios) y el campo `minimo` de `POST /ajustes` | Cubre la pantalla *Ajustar inventario* y la configuración inicial |
| **Cantidades** | Enteros | Los ejemplos del documento son enteros |

---

## 11. Limitaciones conocidas

* **Sin transacciones entre APIs.** Si dos entregas del mismo recurso llegan al mismo tiempo, ambas podrían pasar
  la validación de disponible. Para esta versión se acepta.
* **Listados en memoria.** Las listas se paginan después de leer los datos filtrados; es suficiente para el
  tamaño de este proyecto. Con miles de registros habría que paginar en la base de datos.
* **Plan gratis de Render.** Las APIs se duermen; la primera petición tarda ~50 s.
* **Sin recuperación de contraseña ni cierre de sesión en el servidor.** El token expira solo (`JWT_EXPIRA_MIN`).
* **Sin límite de intentos de login.**

---

## 12. Problemas comunes

| Síntoma | Causa probable |
|---|---|
| `RuntimeError: Faltan SUPABASE_URL y SUPABASE_KEY` | Falta el `.env`, o usa `DB_MODE=memory` / `scripts/levantar_local.py` |
| `RuntimeError: Faltan variables de entorno: JWT_SECRET...` | `JWT_SECRET` y `SERVICE_API_KEY` deben estar definidas (iguales en las 5) |
| `401 Token inválido` en una API distinta a Usuarios | `JWT_SECRET` distinto entre APIs |
| `401 Clave de servicio inválida` al llamar entre APIs | `SERVICE_API_KEY` distinta entre APIs |
| `503 No se pudo contactar a API de ...` | La otra API está apagada, durmiendo en Render, o su `*_API_URL` está mal |
| `409` al crear un centro | Código repetido, el usuario no es admin, o el admin ya tiene centro |
| `new row violates ... ON CONFLICT` al guardar mínimos | No corriste `database/schema.sql` completo |
