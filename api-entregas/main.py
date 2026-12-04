"""API de Entregas (SENTIR)

Registra y consulta las entregas de recursos que hace cada centro de acopio.
Es la única dueña de las tablas `entregas` y `entrega_items`.
"""
import logging
import os
from typing import Literal, Optional

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, HTTPException, Path, Query, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

load_dotenv()

import auth  # noqa: E402
import clientes  # noqa: E402
from db import entregas, items_de  # noqa: E402
from db import items as tabla_items  # noqa: E402
from servicios_http import ErrorServicio, error_503  # noqa: E402
from utiles import (R401, R403, R503, codigo, err, fecha_hora_actual,  # noqa: E402
                    filtros_mes, paginar, validar_items)

log = logging.getLogger("api-entregas")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

auth.verificar_configuracion()

TipoDestinatario = Literal["organizacion_comunitaria", "familia", "institucion", "persona_natural", "otro"]
ORIGENES = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]

DESCRIPCION = """
Servicio de **SENTIR** que registra las entregas de recursos a familias, organizaciones e
instituciones. Es el único que lee y escribe las tablas `entregas` y `entrega_items`.

Este servicio **no** lee las tablas de otros. Todo lo que necesita saber lo pregunta por HTTP:

| Acción en esta API | Llamada a otra API |
|---|---|
| Saber cuál es el centro del admin | Centros: `GET /centros?id_admin=` y `GET /centros/{id}` |
| Comprobar que los recursos existen | Inventario: `GET /recursos` |
| Comprobar que hay suficiente | Inventario: `GET /centros/{id}/inventario` |
| Mostrar el nombre de quien registró | Usuarios: `GET /usuarios/{id}` |

### Reglas

* Solo el **admin de un centro** registra entregas, y los recursos salen **de su centro**
  (no se envía `id_centro`).
* No se puede entregar más de lo disponible: responde `409` con el disponible actual.
* Una entrega tiene uno o varios ítems (recurso + cantidad entera mayor que 0).
* Toda entrega registrada queda `completada` y descuenta del inventario desde ese momento.
* El código `ENT-025` es el id de la entrega con formato de presentación.
* La fecha y la hora las pone el servidor (hora de Colombia).

### Dependencia circular

Entregas le pregunta el disponible a Inventario, e Inventario le pide a Entregas los totales
(`/entregas/resumen`). Son lecturas y ninguna dispara a la otra en cadena, así que se acepta
en la primera versión. La validación de disponible no es transaccional: dos entregas simultáneas
del mismo recurso podrían pasar ambas la revisión.

### Errores

Los errores responden con el cuerpo `{"detail": "mensaje"}` (en los `422`, `detail` es una lista con los campos inválidos).
"""

app = FastAPI(
    title="API de Entregas · SENTIR",
    version="1.0.0",
    description=DESCRIPCION,
    telemetry={"logs": False},
    openapi_tags=[
        {"name": "Entregas", "description": "Registro y consulta de entregas."},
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
    cantidad: int = Field(..., description="Cantidad a entregar, mayor que 0", examples=[15])


class EntregaCrear(BaseModel):
    tipo_destinatario: TipoDestinatario = Field(..., examples=["organizacion_comunitaria"])
    destinatario: str = Field(..., min_length=2, max_length=120, examples=["Hogar San José"])
    contacto: Optional[str] = Field(None, max_length=80, description="Persona de contacto",
                                    examples=["Ana Torres"])
    telefono: Optional[str] = Field(None, max_length=20, examples=["3156021840"])
    motivo: str = Field(..., min_length=3, max_length=300,
                        examples=["Apoyo alimentario y de higiene para 6 familias vinculadas al hogar."])
    items: list[ItemEntrada] = Field(..., description="Recursos y cantidades (al menos uno)")


class InventarioActualizado(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    nombre: str = Field(..., examples=["Arroz"])
    unidad: str = Field(..., examples=["kg"])
    antes: int = Field(..., description="Disponible antes de la entrega", examples=[120])
    ahora: int = Field(..., description="Disponible después de la entrega", examples=[105])


class EntregaCreada(BaseModel):
    id_entrega: int = Field(..., examples=[25])
    codigo: str = Field(..., examples=["ENT-025"])
    estado: str = Field("completada", examples=["completada"])
    fecha: str = Field(..., examples=["2026-10-07"])
    hora: str = Field(..., examples=["10:35:00"])
    registrado_por: str = Field(..., examples=["María Fernanda López"])
    inventario_actualizado: list[InventarioActualizado]


class ItemDetalle(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    nombre: str = Field(..., examples=["Arroz"])
    unidad: str = Field(..., examples=["kg"])
    cantidad: int = Field(..., examples=[15])


class EntregaDetalle(BaseModel):
    id_entrega: int = Field(..., examples=[25])
    codigo: str = Field(..., examples=["ENT-025"])
    estado: str = Field("completada", examples=["completada"])
    id_centro: int = Field(..., examples=[12])
    tipo_destinatario: str = Field(..., examples=["organizacion_comunitaria"])
    destinatario: str = Field(..., examples=["Hogar San José"])
    contacto: Optional[str] = Field(None, examples=["Ana Torres"])
    telefono: Optional[str] = Field(None, examples=["3156021840"])
    motivo: str = Field(..., examples=["Apoyo alimentario y de higiene para 6 familias."])
    registrado_por: Optional[str] = Field(None, examples=["María Fernanda López"])
    fecha: str = Field(..., examples=["2026-10-07"])
    hora: str = Field(..., examples=["10:35:00"])
    items: list[ItemDetalle]


class EntregaResumen(BaseModel):
    id_entrega: int = Field(..., examples=[25])
    codigo: str = Field(..., examples=["ENT-025"])
    id_centro: int = Field(..., examples=[12])
    fecha: str = Field(..., examples=["2026-10-07"])
    hora: str = Field(..., examples=["10:35:00"])
    destinatario: str = Field(..., examples=["Hogar San José"])
    resumen: str = Field(..., description="Texto corto con los recursos", examples=["15 kg Arroz · 6 kits Kits de aseo"])


class PaginaEntregas(BaseModel):
    total: int = Field(..., description="Entregas que cumplen el filtro", examples=[25])
    page: int = Field(..., examples=[1])
    size: int = Field(..., examples=[3])
    items: list[EntregaResumen]


class TotalRecurso(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    total: int = Field(..., description="Cantidad total entregada de ese recurso", examples=[15])


class ItemMovimiento(BaseModel):
    id_recurso: int
    cantidad: int


class Movimiento(BaseModel):
    codigo: str = Field(..., examples=["ENT-025"])
    fecha: str = Field(..., examples=["2026-10-07"])
    hora: str = Field(..., examples=["10:35:00"])
    creado_en: Optional[str] = Field(None, description="Marca de tiempo exacta (UTC) para ordenar el historial")
    titulo: str = Field(..., description="Nombre del destinatario", examples=["Hogar San José"])
    items: list[ItemMovimiento]


class Salud(BaseModel):
    servicio: str = Field(..., examples=["api-entregas"])
    estado: str = Field(..., examples=["ok"])
    docs: str = Field(..., examples=["/docs"])


IdEntrega = Path(..., description="Id de la entrega", examples=[25])
R404_ENT = {404: err("La entrega no existe", "La entrega 99 no existe")}


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def centro_del_admin(actor: auth.Actor, id_centro: Optional[int] = None) -> dict:
    """Centro del admin. Si se indica `id_centro`, comprueba que sea el suyo."""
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
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el admin de este centro puede ver sus entregas.")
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
    return {"servicio": "api-entregas", "estado": "ok", "docs": "/docs"}


@app.get("/salud", tags=["Salud"], summary="Salud propia y de las APIs de las que depende")
def salud():
    """Indica si las APIs de Centros, Inventario y Usuarios responden desde este servicio."""
    return {"servicio": "api-entregas", "estado": "ok", **clientes.salud_dependencias()}


@app.post(
    "/entregas", response_model=EntregaCreada, status_code=status.HTTP_201_CREATED,
    tags=["Entregas"], summary="Registrar una entrega",
    responses={
        **R401, **R403, **R503,
        400: err("Lista de ítems vacía, cantidad menor o igual a 0, o recurso repetido",
                 "La cantidad del recurso 3 debe ser mayor que 0"),
        404: err("Un recurso no existe", "El recurso 99 no existe"),
        409: err("No hay suficiente disponible, o el centro no está activo",
                 "No hay suficiente Arroz: disponible 120 kg, solicitado 200 kg"),
    },
)
def crear_entrega(datos: EntregaCrear, actor: auth.Actor = Depends(auth.requiere("admin"))):
    """Solo el **admin de un centro**. Los recursos salen de **su** centro.

    1. Valida los ítems (no vacíos, cantidades > 0, sin recursos repetidos).
    2. Busca el centro del admin en la API de Centros.
    3. Comprueba en la API de Inventario que cada recurso exista y que haya suficiente disponible.
    4. Guarda la entrega con fecha y hora del servidor.

    La respuesta incluye el inventario antes y después, que es lo que muestra la pantalla
    *Entrega registrada*."""
    limpios = validar_items(datos.items)
    try:
        centro = clientes.centro_de_admin(actor.id)
        if centro is None:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "No tienes un centro asignado.")
        cat = clientes.catalogo_recursos()
        disponibles = clientes.disponibles(centro["id_centro"])
    except ErrorServicio as e:
        raise error_503(e)
    if centro["estado"] != "activo":
        raise HTTPException(status.HTTP_409_CONFLICT,
                            f"El centro {centro['id_centro']} está '{centro['estado']}' y no puede hacer entregas")

    actualizado = []
    for it in limpios:
        recurso = cat.get(it["id_recurso"])
        if recurso is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"El recurso {it['id_recurso']} no existe")
        antes = disponibles.get(it["id_recurso"], 0)
        if it["cantidad"] > antes:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                f"No hay suficiente {recurso['nombre']}: disponible {antes} {recurso['unidad']}, "
                f"solicitado {it['cantidad']} {recurso['unidad']}")
        actualizado.append({"id_recurso": it["id_recurso"], "nombre": recurso["nombre"],
                            "unidad": recurso["unidad"], "antes": antes, "ahora": antes - it["cantidad"]})

    fecha, hora = fecha_hora_actual()
    entrega = entregas.crear({
        "id_centro": centro["id_centro"], "tipo_destinatario": datos.tipo_destinatario,
        "destinatario": datos.destinatario.strip(), "contacto": datos.contacto,
        "telefono": datos.telefono, "motivo": datos.motivo.strip(),
        "registrado_por": actor.id, "fecha": fecha, "hora": hora,
    })
    try:
        tabla_items.crear_muchos([{**it, "id_entrega": entrega["id_entrega"]} for it in limpios])
    except Exception:
        # No dejar una entrega sin ítems: se deshace la cabecera.
        entregas.eliminar(entrega["id_entrega"])
        raise
    log.info("Entrega %s registrada en el centro %s por el usuario %s",
             entrega["id_entrega"], centro["id_centro"], actor.id)
    return {"id_entrega": entrega["id_entrega"], "codigo": codigo("ENT", entrega["id_entrega"]),
            "estado": "completada", "fecha": fecha, "hora": hora, "registrado_por": actor.nombre,
            "inventario_actualizado": actualizado}


@app.get("/entregas", response_model=PaginaEntregas, tags=["Entregas"],
         summary="Listar entregas", responses={**R401, **R403, **R503})
def listar_entregas(
    centro: Optional[int] = Query(None, description="Id del centro"),
    mes: Optional[str] = Query(None, description="Mes en formato AAAA-MM", examples=["2026-10"]),
    page: int = Query(1, ge=1, description="Página (desde 1)"),
    size: int = Query(20, ge=1, le=100, description="Elementos por página"),
    actor: auth.Actor = Depends(auth.requiere("admin", "superadmin")),
):
    """Lista de entregas, de la más reciente a la más antigua.

    * **Admin:** ve las de su centro. Si no envía `centro`, se usa el suyo; si envía otro, responde 403.
    * **Superadmin:** ve todas y puede filtrar por centro."""
    filtros = filtros_mes(mes)
    if actor.rol == "admin":
        centro = centro_del_admin(actor, centro)["id_centro"]
    if centro is not None:
        filtros.append(("id_centro", "eq", centro))

    pagina = paginar(entregas.listar(filtros, orden="id_entrega", desc=True), page, size)
    cat = catalogo()
    agrupados = items_de([e["id_entrega"] for e in pagina["items"]])
    pagina["items"] = [
        {"id_entrega": e["id_entrega"], "codigo": codigo("ENT", e["id_entrega"]),
         "id_centro": e["id_centro"], "fecha": e["fecha"], "hora": e["hora"],
         "destinatario": e["destinatario"],
         "resumen": texto_resumen(agrupados[e["id_entrega"]], cat)}
        for e in pagina["items"]
    ]
    return pagina


# Los endpoints fijos (/resumen y /movimientos) van antes de /entregas/{id}.
@app.get("/entregas/resumen", response_model=list[TotalRecurso], tags=["Integración"],
         summary="Total entregado por recurso (uso interno)",
         dependencies=[Depends(auth.solo_servicio)],
         responses={401: err("Falta la cabecera X-Service-Key o no coincide",
                             "Clave de servicio inválida. Este endpoint es solo para otras APIs.")})
def resumen_por_recurso(centro: int = Query(..., description="Id del centro", examples=[12])):
    """Lo llama la API de Inventario. Suma las cantidades entregadas por un centro, por recurso.
    Si el centro no tiene entregas responde una lista vacía."""
    ids = [e["id_entrega"] for e in entregas.listar({"id_centro": centro})]
    totales: dict = {}
    for lista in items_de(ids).values():
        for it in lista:
            totales[it["id_recurso"]] = totales.get(it["id_recurso"], 0) + it["cantidad"]
    return [{"id_recurso": r, "total": t} for r, t in sorted(totales.items())]


@app.get("/entregas/movimientos", response_model=list[Movimiento], tags=["Integración"],
         summary="Entregas de un centro para el historial (uso interno)",
         dependencies=[Depends(auth.solo_servicio)],
         responses={401: err("Falta la cabecera X-Service-Key o no coincide",
                             "Clave de servicio inválida. Este endpoint es solo para otras APIs.")})
def movimientos(
    centro: int = Query(..., description="Id del centro", examples=[12]),
    mes: Optional[str] = Query(None, description="Mes en formato AAAA-MM", examples=["2026-10"]),
):
    """Lo llama la API de Inventario para armar la actividad del centro y sus contadores.
    Devuelve todas las entregas del centro (o del mes), de la más reciente a la más antigua."""
    filas = entregas.listar([("id_centro", "eq", centro)] + filtros_mes(mes),
                            orden="id_entrega", desc=True)
    agrupados = items_de([e["id_entrega"] for e in filas])
    return [
        {"codigo": codigo("ENT", e["id_entrega"]), "fecha": e["fecha"], "hora": e["hora"], "creado_en": e.get("creado_en"),
         "titulo": e["destinatario"], "items": agrupados[e["id_entrega"]]}
        for e in filas
    ]


@app.get("/entregas/{entrega_id}", response_model=EntregaDetalle, tags=["Entregas"],
         summary="Detalle de una entrega", responses={**R401, **R403, **R404_ENT, **R503})
def obtener_entrega(entrega_id: int = IdEntrega,
                    actor: auth.Actor = Depends(auth.requiere("admin", "superadmin"))):
    """Devuelve la entrega con el nombre de quien la registró y los recursos con su nombre y unidad.
    La puede ver el admin del centro o el superadmin."""
    e = entregas.obtener(entrega_id)
    if not e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"La entrega {entrega_id} no existe")
    if actor.rol == "admin":
        centro_del_admin(actor, e["id_centro"])
    cat = catalogo()
    lineas = items_de([entrega_id])[entrega_id]
    return {
        "id_entrega": entrega_id, "codigo": codigo("ENT", entrega_id), "estado": "completada",
        "id_centro": e["id_centro"], "tipo_destinatario": e["tipo_destinatario"],
        "destinatario": e["destinatario"], "contacto": e.get("contacto"),
        "telefono": e.get("telefono"), "motivo": e["motivo"],
        "registrado_por": clientes.nombre_usuario(e["registrado_por"]),
        "fecha": e["fecha"], "hora": e["hora"],
        "items": [{"id_recurso": it["id_recurso"], "cantidad": it["cantidad"],
                   "nombre": cat.get(it["id_recurso"], {}).get("nombre", f"Recurso {it['id_recurso']}"),
                   "unidad": cat.get(it["id_recurso"], {}).get("unidad", "")} for it in lineas],
    }
