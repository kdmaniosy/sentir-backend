"""API de Usuarios (SENTIR)

Registro, inicio de sesión y roles. Emite el token JWT que usan las demás APIs.
Es la única dueña de la tabla `usuarios`.
"""
import logging
import os
from contextlib import asynccontextmanager
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

import auth  # noqa: E402
import claves  # noqa: E402
from db import ConflictoUnico, usuarios  # noqa: E402
from utiles import R401, R403, err  # noqa: E402

log = logging.getLogger("api-usuarios")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

auth.verificar_configuracion()

Rol = Literal["superadmin", "admin", "donante"]
PATRON_CORREO = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
ORIGENES = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
EXPIRA_MIN = int(os.getenv("JWT_EXPIRA_MIN", "480"))

DESCRIPCION = """
Servicio de **SENTIR** que maneja las cuentas de usuario. Es el único que lee y escribe la tabla
`usuarios` y el único que emite tokens.

### Roles

| Rol | Cómo se crea | Qué hace en SENTIR |
|---|---|---|
| `donante` | Se registra solo con `POST /auth/registro` | Dona a los centros de acopio |
| `admin` | Lo crea el superadmin con `POST /admins` | Gestiona un centro de acopio |
| `superadmin` | Se crea al arrancar con `SUPERADMIN_CORREO` y `SUPERADMIN_CLAVE` | Crea admins y centros |

### Token

`POST /auth/login` devuelve un JWT firmado con `JWT_SECRET`. Las otras cuatro APIs lo verifican
sin llamar a esta. Trae el id del usuario (`sub`), su `rol` y su `nombre`. El centro de un admin
no va en el token: cada API lo consulta a la API de Centros.

### Quién usa cada endpoint

* **App móvil:** `/auth/registro`, `/auth/login`, `/usuarios/me`.
* **Superadmin:** `/admins`, `GET /usuarios`.
* **Otras APIs:** `GET /usuarios/{id}` con la cabecera `X-Service-Key`, para mostrar nombres.

### Errores

Los errores responden con el cuerpo `{"detail": "mensaje"}` (en los `422`, `detail` es una lista con los campos inválidos).
"""


# ----------------------------------------------------------------------
# Arranque: crea el superadmin inicial si no existe
# ----------------------------------------------------------------------
def asegurar_superadmin() -> None:
    correo = os.getenv("SUPERADMIN_CORREO", "").strip().lower()
    clave = os.getenv("SUPERADMIN_CLAVE", "")
    nombre = os.getenv("SUPERADMIN_NOMBRE", "Super Administrador")
    if not correo or not clave:
        log.warning("SUPERADMIN_CORREO / SUPERADMIN_CLAVE no están definidos: no se creó superadmin.")
        return
    if usuarios.listar({"correo": correo}, limite=1):
        return
    usuarios.crear({"nombre": nombre, "correo": correo, "clave_hash": claves.hashear(clave),
                    "rol": "superadmin"})
    log.info("Superadmin inicial creado: %s", correo)


@asynccontextmanager
async def ciclo_de_vida(app: FastAPI):
    asegurar_superadmin()
    yield


app = FastAPI(
    title="API de Usuarios · SENTIR",
    version="1.0.0",
    description=DESCRIPCION,
    telemetry={"logs": False},
    lifespan=ciclo_de_vida,
    openapi_tags=[
        {"name": "Autenticación", "description": "Registro de donantes e inicio de sesión."},
        {"name": "Usuarios", "description": "Consulta de usuarios y alta de administradores."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
)

app.add_middleware(CORSMiddleware, allow_origins=ORIGENES, allow_methods=["*"], allow_headers=["*"])


# ----------------------------------------------------------------------
# Esquemas
# ----------------------------------------------------------------------
class RegistroDonante(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=100, examples=["Banco de Alimentos"],
                        description="Nombre de la persona u organización donante")
    correo: str = Field(..., pattern=PATRON_CORREO, max_length=120,
                        examples=["contacto@bancodealimentos.org"])
    clave: str = Field(..., min_length=8, max_length=128, examples=["Clave-segura-123"],
                       description="Mínimo 8 caracteres")


class NuevoAdmin(RegistroDonante):
    """Datos del administrador de centro que crea el superadmin."""


class Login(BaseModel):
    correo: str = Field(..., examples=["contacto@bancodealimentos.org"])
    clave: str = Field(..., examples=["Clave-segura-123"])


class Usuario(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: int = Field(..., examples=[3])
    nombre: str = Field(..., examples=["Banco de Alimentos"])
    correo: str = Field(..., examples=["contacto@bancodealimentos.org"])
    rol: Rol = Field(..., examples=["donante"])
    creado_en: Optional[str] = Field(None, description="Fecha de registro (ISO 8601, UTC)")


class UsuarioInterno(BaseModel):
    """Lo mínimo que necesitan las otras APIs para mostrar un nombre."""
    model_config = ConfigDict(extra="ignore")
    id: int = Field(..., examples=[3])
    nombre: str = Field(..., examples=["Banco de Alimentos"])
    rol: Rol = Field(..., examples=["donante"])


class TokenRespuesta(BaseModel):
    access_token: str = Field(..., description="Token JWT")
    token_type: str = Field("bearer", examples=["bearer"])
    expira_en_min: int = Field(..., examples=[480])
    usuario: Usuario


IdUsuario = Path(..., description="Id del usuario", examples=[3])


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def crear_usuario(datos: RegistroDonante, rol: str) -> dict:
    correo = datos.correo.strip().lower()
    if usuarios.listar({"correo": correo}, limite=1):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe una cuenta con el correo {correo}")
    try:
        return usuarios.crear({"nombre": datos.nombre.strip(), "correo": correo,
                               "clave_hash": claves.hashear(datos.clave), "rol": rol})
    except ConflictoUnico:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe una cuenta con el correo {correo}")


R409_CORREO = {409: err("El correo ya está registrado", "Ya existe una cuenta con el correo a@b.co")}


# ----------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------
@app.get("/", tags=["Salud"], summary="Estado del servicio")
def salud():
    """Responde `ok` si el servicio está en línea. Render lo usa como health check."""
    return {"servicio": "api-usuarios", "estado": "ok", "docs": "/docs"}


@app.post("/auth/registro", response_model=Usuario, status_code=status.HTTP_201_CREATED,
          tags=["Autenticación"], summary="Registrar un donante", responses=R409_CORREO)
def registrar_donante(datos: RegistroDonante):
    """Crea una cuenta de **donante**. El rol no se puede elegir: siempre es `donante`.
    El correo se guarda en minúsculas y no puede repetirse."""
    return crear_usuario(datos, "donante")


@app.post("/auth/login", response_model=TokenRespuesta, tags=["Autenticación"],
          summary="Iniciar sesión",
          responses={401: err("Correo o contraseña incorrectos", "Correo o contraseña incorrectos.")})
def iniciar_sesion(datos: Login):
    """Devuelve un token JWT para usar en `Authorization: Bearer <token>` en las cuatro APIs
    restantes. Por seguridad, el mensaje de error es el mismo si el correo no existe o la
    contraseña es incorrecta."""
    filas = usuarios.listar({"correo": datos.correo.strip().lower()}, limite=1)
    usuario = filas[0] if filas else None
    if not usuario or not claves.verificar(datos.clave, usuario["clave_hash"]):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Correo o contraseña incorrectos.")
    token = auth.crear_token(usuario["id"], usuario["rol"], usuario["nombre"], EXPIRA_MIN)
    return {"access_token": token, "token_type": "bearer", "expira_en_min": EXPIRA_MIN,
            "usuario": usuario}


@app.post("/admins", response_model=Usuario, status_code=status.HTTP_201_CREATED,
          tags=["Usuarios"], summary="Crear un administrador de centro",
          responses={**R401, **R403, **R409_CORREO})
def crear_admin(datos: NuevoAdmin, actor: auth.Actor = Depends(auth.requiere("superadmin"))):
    """Solo el **superadmin**. Crea la cuenta; después se asigna a un centro con
    `POST /centros` en la API de Centros (un admin administra un solo centro)."""
    return crear_usuario(datos, "admin")


@app.get("/usuarios", response_model=list[Usuario], tags=["Usuarios"],
         summary="Listar usuarios", responses={**R401, **R403})
def listar_usuarios(
    rol: Optional[Rol] = Query(None, description="Filtrar por rol"),
    actor: auth.Actor = Depends(auth.requiere("superadmin")),
):
    """Solo el **superadmin**. Sirve, por ejemplo, para elegir qué admin asignar a un centro."""
    return usuarios.listar({"rol": rol} if rol else None, orden="id")


@app.get("/usuarios/me", response_model=Usuario, tags=["Usuarios"],
         summary="Mi cuenta", responses={**R401, **R403,
                                          404: err("La cuenta ya no existe", "El usuario 3 no existe")})
def mi_cuenta(actor: auth.Actor = Depends(auth.requiere("superadmin", "admin", "donante"))):
    """Devuelve los datos del usuario dueño del token."""
    usuario = usuarios.obtener(actor.id)
    if not usuario:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El usuario {actor.id} no existe")
    return usuario


@app.get("/usuarios/{usuario_id}", response_model=UsuarioInterno, tags=["Usuarios"],
         summary="Consultar un usuario (uso interno)",
         responses={**R401, **R403, 404: err("El usuario no existe", "El usuario 99 no existe")})
def obtener_usuario(usuario_id: int = IdUsuario,
                    actor: auth.Actor = Depends(auth.requiere("servicio", "superadmin"))):
    """Lo llaman las otras APIs (con `X-Service-Key`) para mostrar el nombre de un donante o de
    un admin, y para comprobar que un usuario es admin antes de asignarlo a un centro.
    También lo puede usar el superadmin. Nunca devuelve el correo ni la contraseña."""
    usuario = usuarios.obtener(usuario_id)
    if not usuario:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El usuario {usuario_id} no existe")
    return usuario
