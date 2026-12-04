"""API de Centros (SENTIR)

Registro, consulta y edición de los centros de acopio. Es la única dueña de la tabla `centros`.
"""
import logging
import os
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

import auth  # noqa: E402
import clientes  # noqa: E402
from db import ConflictoUnico, centros  # noqa: E402
from servicios_http import ErrorServicio, error_503  # noqa: E402
from utiles import R401, R403, R503, err  # noqa: E402

log = logging.getLogger("api-centros")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

auth.verificar_configuracion()

Estado = Literal["activo", "inactivo"]
ORIGENES = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]

# Campos que el admin de un centro puede editar en la pantalla "Editar perfil".
CAMPOS_ADMIN = {"nombre", "direccion", "telefono", "correo", "horario_atencion"}
# Campos que no admiten null porque son obligatorios
CAMPOS_OBLIGATORIOS = ("codigo", "nombre", "direccion", "municipio", "departamento",
                       "estado", "latitud", "longitud", "id_admin")

DESCRIPCION = """
Servicio de **SENTIR** que administra los centros de acopio. Es el único que lee y escribe
la tabla `centros`.

Este servicio **no** lee la tabla de usuarios. Cuando el superadmin asigna un admin a un centro,
pregunta a la **API de Usuarios** por HTTP si ese usuario existe y es admin.

### Reglas

* Un centro tiene un **código único** (por ejemplo `OC-001`).
* Un admin administra **un solo centro**.
* Solo el **superadmin** crea centros y puede cambiar su código, municipio, departamento,
  estado y admin.
* El **admin del centro** solo edita nombre, dirección, teléfono, correo y horario de atención.
* Los donantes solo ven centros `activo`.

### Quién usa cada endpoint

* **App móvil:** listar centros, ver el perfil, editar el perfil, crear centros (superadmin).
* **Otras APIs (con `X-Service-Key`):** `GET /centros/{id}` para comprobar que un centro existe y
  saber quién es su admin; `GET /centros?id_admin=` para saber cuál es el centro de un admin.

### Errores

Los errores responden con el cuerpo `{"detail": "mensaje"}` (en los `422`, `detail` es una lista con los campos inválidos).
"""

app = FastAPI(
    title="API de Centros · SENTIR",
    version="1.0.0",
    description=DESCRIPCION,
    telemetry={"logs": False},
    openapi_tags=[
        {"name": "Centros", "description": "Listado, perfil, creación y edición de centros de acopio."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
)

app.add_middleware(CORSMiddleware, allow_origins=ORIGENES, allow_methods=["*"], allow_headers=["*"])


# ----------------------------------------------------------------------
# Esquemas
# ----------------------------------------------------------------------
class CentroBase(BaseModel):
    codigo: str = Field(..., pattern=r"^[A-Z]{2,4}-\d{3}$", examples=["OC-001"],
                        description="Código único, por ejemplo OC-001")
    nombre: str = Field(..., min_length=2, max_length=100, examples=["Centro Ocaña"])
    estado: Estado = Field("activo", examples=["activo"])
    direccion: str = Field(..., min_length=3, max_length=200, examples=["Calle 12 # 8-45, barrio Santa Clara"])
    municipio: str = Field(..., min_length=2, max_length=80, examples=["Ocaña"])
    departamento: str = Field(..., min_length=2, max_length=80, examples=["Norte de Santander"])
    horario_atencion: Optional[str] = Field(None, max_length=120, examples=["Lunes a viernes · 8:00-17:00"])
    telefono: Optional[str] = Field(None, max_length=20, examples=["+57 315 456 7890"])
    correo: Optional[str] = Field(None, max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
                                  examples=["ocana@sentir.org"])
    latitud: float = Field(..., ge=-90, le=90, examples=[8.2373])
    longitud: float = Field(..., ge=-180, le=180, examples=[-73.3559])


class CentroCrear(CentroBase):
    """Datos para crear un centro. `id_superadmin` sale del token."""
    id_admin: int = Field(..., description="Id del usuario (rol admin) que administrará el centro",
                          examples=[2])


class CentroActualizar(BaseModel):
    """Envía solo los campos que quieres cambiar."""
    codigo: Optional[str] = Field(None, pattern=r"^[A-Z]{2,4}-\d{3}$", examples=["OC-001"])
    nombre: Optional[str] = Field(None, min_length=2, max_length=100, examples=["Centro Ocaña"])
    estado: Optional[Estado] = None
    direccion: Optional[str] = Field(None, min_length=3, max_length=200)
    municipio: Optional[str] = Field(None, min_length=2, max_length=80)
    departamento: Optional[str] = Field(None, min_length=2, max_length=80)
    horario_atencion: Optional[str] = Field(None, max_length=120)
    telefono: Optional[str] = Field(None, max_length=20)
    correo: Optional[str] = Field(None, max_length=120, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    latitud: Optional[float] = Field(None, ge=-90, le=90)
    longitud: Optional[float] = Field(None, ge=-180, le=180)
    id_admin: Optional[int] = Field(None, description="Solo el superadmin puede reasignar el admin")


class Centro(CentroBase):
    model_config = ConfigDict(extra="ignore")
    id_centro: int = Field(..., examples=[12])
    id_admin: int = Field(..., examples=[2])
    id_superadmin: int = Field(..., examples=[1])
    creado_en: Optional[str] = None
    actualizado_en: Optional[str] = None


class Administrador(BaseModel):
    id: int = Field(..., examples=[2])
    nombre: Optional[str] = Field(None, description="null si la API de Usuarios no respondió",
                                  examples=["María Fernanda López"])


class CentroDetalle(Centro):
    """El centro con el nombre del administrador asignado (pantalla Perfil del centro)."""
    administrador: Optional[Administrador] = None


class CentroResumen(BaseModel):
    """Lo que necesita la lista de centros del área y el mapa."""
    model_config = ConfigDict(extra="ignore")
    id_centro: int = Field(..., examples=[12])
    nombre: str = Field(..., examples=["Centro Ocaña"])
    latitud: float = Field(..., examples=[8.2373])
    longitud: float = Field(..., examples=[-73.3559])


class Salud(BaseModel):
    servicio: str = Field(..., examples=["api-centros"])
    estado: str = Field(..., examples=["ok"])
    docs: str = Field(..., examples=["/docs"])


IdCentro = Path(..., description="Id del centro", examples=[12])
R404 = {404: err("El centro no existe", "El centro 99 no existe")}


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def obtener_o_404(id_centro: int) -> dict:
    centro = centros.obtener(id_centro)
    if not centro:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El centro {id_centro} no existe")
    return centro


def validar_admin(id_admin: int, centro_actual: Optional[int] = None) -> None:
    """El usuario debe existir, ser admin y no administrar ya otro centro."""
    try:
        usuario = clientes.obtener_usuario(id_admin)
    except ErrorServicio as e:
        raise error_503(e)
    if usuario is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El usuario {id_admin} no existe")
    if usuario["rol"] != "admin":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"El usuario {id_admin} tiene rol '{usuario['rol']}', no 'admin'")
    otros = [c for c in centros.listar({"id_admin": id_admin}) if c["id_centro"] != centro_actual]
    if otros:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"El admin {id_admin} ya administra el centro {otros[0]['id_centro']}")


def validar_codigo_libre(codigo: str, centro_actual: Optional[int] = None) -> None:
    repetidos = [c for c in centros.listar({"codigo": codigo}) if c["id_centro"] != centro_actual]
    if repetidos:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe un centro con el código {codigo}")


# ----------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------
@app.get("/", response_model=Salud, tags=["Salud"], summary="Estado del servicio")
def salud():
    """Responde `ok` si el servicio está en línea. Render lo usa como health check."""
    return {"servicio": "api-centros", "estado": "ok", "docs": "/docs"}


@app.get("/salud", tags=["Salud"], summary="Salud propia y de la API de Usuarios")
def salud_completa():
    """Indica si la API de Usuarios responde desde este servicio."""
    return {"servicio": "api-centros", "estado": "ok", "api_usuarios": clientes.salud_usuarios()}


@app.get("/centros", response_model=list[CentroResumen], tags=["Centros"],
         summary="Listar centros", responses={**R401, **R403})
def listar_centros(
    departamento: Optional[str] = Query(None, description="Departamento (sin distinguir mayúsculas)",
                                        examples=["Norte de Santander"]),
    estado: Optional[Estado] = Query(None, description="Filtrar por estado"),
    id_admin: Optional[int] = Query(None, description="Centro que administra ese usuario"),
    actor: auth.Actor = Depends(auth.actor_actual),
):
    """Lista de centros con nombre y coordenadas, ordenados por nombre. Los filtros son opcionales
    y se pueden combinar. Si ninguno cumple, responde una lista vacía.

    * Un **donante** solo ve centros `activo`.
    * `id_admin` solo lo puede usar el superadmin, otra API, o el propio admin con su id."""
    if id_admin is not None:
        permitido = actor.es_servicio or actor.rol == "superadmin" or (
            actor.rol == "admin" and actor.id == id_admin)
        if not permitido:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Solo el superadmin, otra API o el propio admin pueden buscar por id_admin.")
    filtros = {}
    if estado:
        filtros["estado"] = estado
    if id_admin is not None:
        filtros["id_admin"] = id_admin
    if actor.rol == "donante":
        filtros["estado"] = "activo"
    filas = centros.listar(filtros or None, orden="nombre")
    if departamento:
        filas = [c for c in filas if c["departamento"].casefold() == departamento.strip().casefold()]
    return filas


@app.get("/centros/{id_centro}", response_model=CentroDetalle, tags=["Centros"],
         summary="Consultar un centro (perfil)", responses={**R401, **R403, **R404})
def obtener_centro(id_centro: int = IdCentro, actor: auth.Actor = Depends(auth.actor_actual)):
    """Devuelve todos los datos del centro y el nombre del administrador asignado.
    Si la API de Usuarios no responde, `administrador.nombre` queda en `null` (no es un error).
    Cuando lo llama otra API no se consulta el nombre."""
    centro = obtener_o_404(id_centro)
    detalle = dict(centro)
    if actor.es_servicio:
        return detalle
    nombre = None
    try:
        usuario = clientes.obtener_usuario(centro["id_admin"])
        nombre = usuario["nombre"] if usuario else None
    except ErrorServicio as e:
        log.warning("No se pudo obtener el nombre del admin: %s", e)
    detalle["administrador"] = {"id": centro["id_admin"], "nombre": nombre}
    return detalle


@app.post(
    "/centros", response_model=Centro, status_code=status.HTTP_201_CREATED, tags=["Centros"],
    summary="Crear un centro",
    responses={
        **R401, **R403, **R503,
        404: err("El admin indicado no existe", "El usuario 99 no existe"),
        409: err("Código repetido, el usuario no es admin o ya tiene un centro",
                 "Ya existe un centro con el código OC-001"),
    },
)
def crear_centro(datos: CentroCrear, actor: auth.Actor = Depends(auth.requiere("superadmin"))):
    """Solo el **superadmin**. Verifica en la API de Usuarios que `id_admin` exista y sea admin.
    `id_superadmin` se toma del token."""
    validar_codigo_libre(datos.codigo)
    validar_admin(datos.id_admin)
    fila = {**datos.model_dump(), "id_superadmin": actor.id}
    try:
        return centros.crear(fila)
    except ConflictoUnico:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Ya existe un centro con ese código o ese admin ya tiene un centro")


@app.put(
    "/centros/{id_centro}", response_model=Centro, tags=["Centros"],
    summary="Actualizar un centro",
    responses={
        **R401, **R403, **R404, **R503,
        400: err("No se envió ningún campo, o se envió null en un campo obligatorio",
                 "No se envió ningún campo para actualizar"),
        409: err("Código repetido o admin con otro centro", "Ya existe un centro con el código OC-001"),
    },
)
def actualizar_centro(
    datos: CentroActualizar,
    id_centro: int = IdCentro,
    actor: auth.Actor = Depends(auth.requiere("superadmin", "admin")),
):
    """Actualización parcial: solo cambian los campos enviados.

    * **Superadmin:** puede cambiar cualquier campo.
    * **Admin del centro:** solo `nombre`, `direccion`, `telefono`, `correo` y `horario_atencion`.
      Si intenta cambiar el código, municipio, departamento, estado o admin, responde 403.
    """
    centro = obtener_o_404(id_centro)
    cambios = datos.model_dump(exclude_unset=True)
    if not cambios:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "No se envió ningún campo para actualizar")
    nulos = [c for c in CAMPOS_OBLIGATORIOS if c in cambios and cambios[c] is None]
    if nulos:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            f"Estos campos no pueden quedar vacíos: {', '.join(nulos)}")

    if actor.rol == "admin":
        if centro["id_admin"] != actor.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                "Solo el admin asignado a este centro puede editarlo.")
        prohibidos = sorted(set(cambios) - CAMPOS_ADMIN)
        if prohibidos:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                f"El admin del centro no puede cambiar: {', '.join(prohibidos)}. "
                f"Solo puede editar: {', '.join(sorted(CAMPOS_ADMIN))}.")

    if "codigo" in cambios and cambios["codigo"] != centro["codigo"]:
        validar_codigo_libre(cambios["codigo"], centro_actual=id_centro)
    if "id_admin" in cambios and cambios["id_admin"] != centro["id_admin"]:
        validar_admin(cambios["id_admin"], centro_actual=id_centro)
    try:
        return centros.actualizar(id_centro, cambios)
    except ConflictoUnico:
        raise HTTPException(status.HTTP_409_CONFLICT,
                            "Ya existe un centro con ese código o ese admin ya tiene un centro")
