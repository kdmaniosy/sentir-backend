"""API de Donaciones (SENTIR)

Registra y consulta las donaciones que reciben los centros de acopio.
Es la única dueña de las tablas `donaciones` y `donacion_items`.
"""
import logging
import os
from typing import Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()

import auth  # noqa: E402
import clientes  # noqa: E402
from db import donaciones, items_de  # noqa: E402
from db import items as tabla_items  # noqa: E402
from servicios_http import ErrorServicio, error_503  # noqa: E402
from utiles import (R401, R403, R503, codigo, err, fecha_hora_actual,  # noqa: E402
                    filtros_mes, paginar, validar_items)

log = logging.getLogger("api-donaciones")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

auth.verificar_configuracion()

ORIGENES = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]

DESCRIPCION = """
Servicio de **SENTIR** que registra las donaciones a los centros de acopio. Es el único que lee y
escribe las tablas `donaciones` y `donacion_items`.

Este servicio **no** lee las tablas de otros. Todo lo que necesita saber lo pregunta por HTTP:

| Acción en esta API | Llamada a otra API |
|---|---|
| Registrar una donación | Centros: `GET /centros/{id}` · Inventario: `GET /recursos` |
| Mostrar nombres de donante y de quien recibió | Usuarios: `GET /usuarios/{id}` |
| Saber cuál es el centro de un admin | Centros: `GET /centros?id_admin=` |

### Reglas

* Una donación tiene **uno o varios ítems** (recurso + cantidad). Las cantidades son enteros mayores que 0.
* **No tiene estado.** Toda donación registrada queda recibida y suma al inventario desde ese momento.
* La fecha y la hora las pone el servidor (hora de Colombia).
* `recibido_por` es el admin asignado al centro en el momento de registrar la donación.
* El código `REC-018` es el id de la donación con formato de presentación.
* Solo se dona a centros `activo`.

### Quién usa cada endpoint

* **App móvil:** el donante registra y consulta sus donaciones; el admin consulta las de su centro.
* **API de Inventario (con `X-Service-Key`):** `/donaciones/resumen` y `/donaciones/movimientos`.

### Errores

Los errores responden con el cuerpo `{"detail": "mensaje"}` (en los `422`, `detail` es una lista con los campos inválidos).
"""

app = FastAPI(
    title="API de Donaciones · SENTIR",
    version="1.0.0",
    description=DESCRIPCION,
    telemetry={"logs": False},
    openapi_tags=[
        {"name": "Donaciones", "description": "Registro y consulta de donaciones."},
        {"name": "Integración", "description": "Endpoints internos que consume la API de Inventario."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
)

app.add_middleware(CORSMiddleware, allow_origins=ORIGENES, allow_methods=["*"], allow_headers=["*"])


# ----------------------------------------------------------------------
# Esquemas
# ----------------------------------------------------------------------
class ItemEntrada(BaseModel):
    id_recurso: int = Field(..., description="Id del recurso en el catálogo de Inventario", examples=[3])
    cantidad: int = Field(..., description="Cantidad a donar, mayor que 0", examples=[40])


class DonacionCrear(BaseModel):
    id_centro: int = Field(..., description="Centro de acopio destino", examples=[12])
    items: list[ItemEntrada] = Field(..., description="Recursos y cantidades (al menos uno)")
    observaciones: Optional[str] = Field(None, max_length=500, examples=["Productos en buen estado."])


class DonacionCreada(BaseModel):
    id_donacion: int = Field(..., examples=[18])
    codigo: str = Field(..., examples=["REC-018"])
    fecha: str = Field(..., examples=["2026-10-06"])
    hora: str = Field(..., examples=["14:20:00"])
    recibido_por: Optional[str] = Field(None, description="Nombre del admin del centro (null si no se pudo consultar)",
                                        examples=["María Fernanda López"])


class ItemDetalle(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    nombre: str = Field(..., examples=["Arroz"])
    unidad: str = Field(..., examples=["kg"])
    cantidad: int = Field(..., examples=[40])


class DonacionDetalle(BaseModel):
    id_donacion: int = Field(..., examples=[18])
    codigo: str = Field(..., examples=["REC-018"])
    id_centro: int = Field(..., examples=[12])
    fecha: str = Field(..., examples=["2026-10-06"])
    hora: str = Field(..., examples=["14:20:00"])
    donante: Optional[str] = Field(None, examples=["Banco de Alimentos"])
    recibido_por: Optional[str] = Field(None, examples=["María Fernanda López"])
    items: list[ItemDetalle]
    observaciones: Optional[str] = Field(None, examples=["Productos en buen estado."])


class DonacionResumen(BaseModel):
    id_donacion: int = Field(..., examples=[18])
    codigo: str = Field(..., examples=["REC-018"])
    id_centro: int = Field(..., examples=[12])
    fecha: str = Field(..., examples=["2026-10-06"])
    hora: str = Field(..., examples=["14:20:00"])
    donante: Optional[str] = Field(None, examples=["Banco de Alimentos"])
    resumen: str = Field(..., description="Texto corto con los recursos", examples=["40 kg Arroz · 12 L Leche"])


class PaginaDonaciones(BaseModel):
    total: int = Field(..., description="Donaciones que cumplen el filtro", examples=[18])
    page: int = Field(..., examples=[1])
    size: int = Field(..., examples=[3])
    items: list[DonacionResumen]


class TotalRecurso(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    total: int = Field(..., description="Cantidad total donada de ese recurso", examples=[135])


class ItemMovimiento(BaseModel):
    id_recurso: int
    cantidad: int


class Movimiento(BaseModel):
    codigo: str = Field(..., examples=["REC-018"])
    fecha: str = Field(..., examples=["2026-10-06"])
    hora: str = Field(..., examples=["14:20:00"])
    creado_en: Optional[str] = Field(None, description="Marca de tiempo exacta (UTC) para ordenar el historial")
    titulo: str = Field(..., description="Nombre del donante", examples=["Banco de Alimentos"])
    items: list[ItemMovimiento]


class Salud(BaseModel):
    servicio: str = Field(..., examples=["api-donaciones"])
    estado: str = Field(..., examples=["ok"])
    docs: str = Field(..., examples=["/docs"])


IdDonacion = Path(..., description="Id de la donación", examples=[18])
R404_DON = {404: err("La donación no existe", "La donación 99 no existe")}


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def centro_del_admin(actor: auth.Actor, id_centro: Optional[int]) -> dict:
    """Centro sobre el que el admin quiere consultar. Si no indica uno, es el suyo."""
    try:
        if id_centro is None:
            centro = clientes.centro_de_admin(actor.id)
            if centro is None:
                raise HTTPException(status.HTTP_403_FORBIDDEN, "No tienes un centro asignado.")
        else:
            centro = clientes.obtener_centro(id_centro)
    except ErrorServicio as e:
        raise error_503(e)
    if centro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El centro {id_centro} no existe")
    if not auth.es_admin_de(actor, centro):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el admin de este centro puede ver sus donaciones.")
    return centro


def catalogo() -> dict:
    try:
        return clientes.catalogo_recursos()
    except ErrorServicio as e:
        raise error_503(e)


def texto_resumen(items: list, cat: dict) -> str:
    partes = []
    for it in items:
        r = cat.get(it["id_recurso"], {"nombre": f"Recurso {it['id_recurso']}", "unidad": ""})
        partes.append(f"{it['cantidad']} {r['unidad']} {r['nombre']}".replace("  ", " ").strip())
    return " · ".join(partes)


# ----------------------------------------------------------------------
# Endpoints
# ----------------------------------------------------------------------
@app.get("/", response_model=Salud, tags=["Salud"], summary="Estado del servicio")
def raiz():
    """Responde `ok` si el servicio está en línea. Render lo usa como health check."""
    return {"servicio": "api-donaciones", "estado": "ok", "docs": "/docs"}


@app.get("/salud", tags=["Salud"], summary="Salud propia y de las APIs de las que depende")
def salud():
    """Indica si las APIs de Centros, Inventario y Usuarios responden desde este servicio."""
    return {"servicio": "api-donaciones", "estado": "ok", **clientes.salud_dependencias()}


@app.post(
    "/donaciones", response_model=DonacionCreada, status_code=status.HTTP_201_CREATED,
    tags=["Donaciones"], summary="Registrar una donación",
    responses={
        **R401, **R403, **R503,
        400: err("Lista de ítems vacía, cantidad menor o igual a 0, o recurso repetido",
                 "La cantidad del recurso 3 debe ser mayor que 0"),
        404: err("El centro o un recurso no existe", "El recurso 99 no existe"),
        409: err("El centro no está activo", "El centro 12 está 'inactivo' y no recibe donaciones"),
    },
)
def crear_donacion(datos: DonacionCrear, actor: auth.Actor = Depends(auth.requiere("donante"))):
    """Solo un **donante**. El id del donante sale del token.

    1. Valida los ítems (no vacíos, cantidades > 0, sin recursos repetidos).
    2. Pregunta a la API de Centros si el centro existe y está activo.
    3. Pregunta a la API de Inventario si cada recurso existe.
    4. Guarda la donación con fecha y hora del servidor y `recibido_por` = admin del centro.

    La donación queda recibida y suma al inventario desde ese momento."""
    limpios = validar_items(datos.items)
    try:
        centro = clientes.obtener_centro(datos.id_centro)
        cat = clientes.catalogo_recursos()
    except ErrorServicio as e:
        raise error_503(e)
    if centro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El centro {datos.id_centro} no existe")
    if centro["estado"] != "activo":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"El centro {datos.id_centro} está '{centro['estado']}' y no recibe donaciones")
    for it in limpios:
        if it["id_recurso"] not in cat:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"El recurso {it['id_recurso']} no existe")

    fecha, hora = fecha_hora_actual()
    donacion = donaciones.crear({
        "id_centro": datos.id_centro, "id_donante": actor.id, "recibido_por": centro["id_admin"],
        "observaciones": datos.observaciones, "fecha": fecha, "hora": hora,
    })
    try:
        tabla_items.crear_muchos([{**it, "id_donacion": donacion["id_donacion"]} for it in limpios])
    except Exception:
        # No dejar una donación sin ítems: se deshace la cabecera.
        donaciones.eliminar(donacion["id_donacion"])
        raise
    log.info("Donación %s registrada en el centro %s por el usuario %s",
             donacion["id_donacion"], datos.id_centro, actor.id)
    return {"id_donacion": donacion["id_donacion"], "codigo": codigo("REC", donacion["id_donacion"]),
            "fecha": fecha, "hora": hora, "recibido_por": clientes.nombre_usuario(centro["id_admin"])}


@app.get("/donaciones", response_model=PaginaDonaciones, tags=["Donaciones"],
         summary="Listar donaciones", responses={**R401, **R403, **R503})
def listar_donaciones(
    centro: Optional[int] = Query(None, description="Id del centro"),
    donante: Optional[int] = Query(None, description="Id del donante"),
    mes: Optional[str] = Query(None, description="Mes en formato AAAA-MM", examples=["2026-10"]),
    page: int = Query(1, ge=1, description="Página (desde 1)"),
    size: int = Query(20, ge=1, le=100, description="Elementos por página"),
    actor: auth.Actor = Depends(auth.requiere("donante", "admin", "superadmin")),
):
    """Lista de donaciones, de la más reciente a la más antigua.

    * **Donante:** solo ve las suyas.
    * **Admin:** ve las de su centro. Si no envía `centro`, se usa el suyo; si envía otro, responde 403.
    * **Superadmin:** ve todas y puede combinar los filtros."""
    filtros = filtros_mes(mes)
    if actor.rol == "donante":
        if donante is not None and donante != actor.id:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Un donante solo puede ver sus propias donaciones.")
        filtros.append(("id_donante", "eq", actor.id))
        if centro is not None:
            filtros.append(("id_centro", "eq", centro))
    else:
        if actor.rol == "admin":
            centro = centro_del_admin(actor, centro)["id_centro"]
        if centro is not None:
            filtros.append(("id_centro", "eq", centro))
        if donante is not None:
            filtros.append(("id_donante", "eq", donante))

    pagina = paginar(donaciones.listar(filtros, orden="id_donacion", desc=True), page, size)
    cat = catalogo()
    agrupados = items_de([d["id_donacion"] for d in pagina["items"]])
    pagina["items"] = [
        {"id_donacion": d["id_donacion"], "codigo": codigo("REC", d["id_donacion"]),
         "id_centro": d["id_centro"], "fecha": d["fecha"], "hora": d["hora"],
         "donante": clientes.nombre_usuario(d["id_donante"]),
         "resumen": texto_resumen(agrupados[d["id_donacion"]], cat)}
        for d in pagina["items"]
    ]
    return pagina


# Los endpoints fijos (/resumen y /movimientos) van antes de /donaciones/{id}.
@app.get("/donaciones/resumen", response_model=list[TotalRecurso], tags=["Integración"],
         summary="Total donado por recurso (uso interno)",
         dependencies=[Depends(auth.solo_servicio)],
         responses={401: err("Falta la cabecera X-Service-Key o no coincide",
                             "Clave de servicio inválida. Este endpoint es solo para otras APIs.")})
def resumen_por_recurso(centro: int = Query(..., description="Id del centro", examples=[12])):
    """Lo llama la API de Inventario. Suma las cantidades donadas a un centro, por recurso.
    Si el centro no tiene donaciones responde una lista vacía."""
    ids = [d["id_donacion"] for d in donaciones.listar({"id_centro": centro})]
    totales: dict = {}
    for lista in items_de(ids).values():
        for it in lista:
            totales[it["id_recurso"]] = totales.get(it["id_recurso"], 0) + it["cantidad"]
    return [{"id_recurso": r, "total": t} for r, t in sorted(totales.items())]


@app.get("/donaciones/movimientos", response_model=list[Movimiento], tags=["Integración"],
         summary="Donaciones de un centro para el historial (uso interno)",
         dependencies=[Depends(auth.solo_servicio)],
         responses={401: err("Falta la cabecera X-Service-Key o no coincide",
                             "Clave de servicio inválida. Este endpoint es solo para otras APIs.")})
def movimientos(
    centro: int = Query(..., description="Id del centro", examples=[12]),
    mes: Optional[str] = Query(None, description="Mes en formato AAAA-MM", examples=["2026-10"]),
):
    """Lo llama la API de Inventario para armar la actividad del centro y sus contadores.
    Devuelve todas las donaciones del centro (o del mes), de la más reciente a la más antigua."""
    filas = donaciones.listar([("id_centro", "eq", centro)] + filtros_mes(mes),
                              orden="id_donacion", desc=True)
    agrupados = items_de([d["id_donacion"] for d in filas])
    return [
        {"codigo": codigo("REC", d["id_donacion"]), "fecha": d["fecha"], "hora": d["hora"], "creado_en": d.get("creado_en"),
         "titulo": clientes.nombre_usuario(d["id_donante"]) or "Donante",
         "items": agrupados[d["id_donacion"]]}
        for d in filas
    ]


@app.get("/donaciones/{donacion_id}", response_model=DonacionDetalle, tags=["Donaciones"],
         summary="Detalle de una donación (recepción)", responses={**R401, **R403, **R404_DON, **R503})
def obtener_donacion(donacion_id: int = IdDonacion,
                     actor: auth.Actor = Depends(auth.requiere("donante", "admin", "superadmin"))):
    """Devuelve la donación con los nombres del donante y de quien la recibió, y los recursos con
    su nombre y unidad. Puede verla el donante dueño, el admin del centro o el superadmin."""
    d = donaciones.obtener(donacion_id)
    if not d:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"La donación {donacion_id} no existe")
    if actor.rol == "donante" and d["id_donante"] != actor.id:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Un donante solo puede ver sus propias donaciones.")
    if actor.rol == "admin":
        centro_del_admin(actor, d["id_centro"])
    cat = catalogo()
    lineas = items_de([donacion_id])[donacion_id]
    return {
        "id_donacion": donacion_id, "codigo": codigo("REC", donacion_id), "id_centro": d["id_centro"],
        "fecha": d["fecha"], "hora": d["hora"],
        "donante": clientes.nombre_usuario(d["id_donante"]),
        "recibido_por": clientes.nombre_usuario(d["recibido_por"]),
        "items": [{"id_recurso": it["id_recurso"], "cantidad": it["cantidad"],
                   "nombre": cat.get(it["id_recurso"], {}).get("nombre", f"Recurso {it['id_recurso']}"),
                   "unidad": cat.get(it["id_recurso"], {}).get("unidad", "")} for it in lineas],
        "observaciones": d.get("observaciones"),
    }
