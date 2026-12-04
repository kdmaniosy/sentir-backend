"""API de Inventario (SENTIR)

Catálogo de recursos y existencias de cada centro. Es la única dueña de las tablas `recursos`,
`centro_recurso_minimo` y `ajustes_inventario`. Las existencias no se guardan: se calculan.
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
import calculos  # noqa: E402
import clientes  # noqa: E402
from db import ConflictoUnico, ajustes, minimos, recursos  # noqa: E402
from servicios_http import ErrorServicio, error_503  # noqa: E402
from utiles import (R401, R403, R503, codigo, err, fecha_hora_actual,  # noqa: E402
                    filtros_mes, paginar)

log = logging.getLogger("api-inventario")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")

auth.verificar_configuracion()

ORIGENES = [o.strip() for o in os.getenv("CORS_ORIGINS", "*").split(",") if o.strip()]
TODOS = ("superadmin", "admin", "donante", "servicio")
Estado = Literal["disponible", "bajo_minimo"]
Prioridad = Literal["alta", "media"]

DESCRIPCION = """
Servicio de **SENTIR** que sabe qué recursos existen y cuánto hay de cada uno en cada centro.
Es el único que lee y escribe las tablas `recursos`, `centro_recurso_minimo` y `ajustes_inventario`.

### Cómo se calcula el inventario

Las existencias **no se guardan**; se calculan cada vez que se piden:

```
disponible = Σ donaciones − Σ entregas + Σ ajustes
faltante   = máx(0, mínimo − disponible)
```

Las donaciones y las entregas las pide a la API de Donaciones y a la API de Entregas por HTTP
(`/donaciones/resumen`, `/entregas/resumen`). Los ajustes y los mínimos son propios.
Un recurso aparece en el inventario de un centro si tiene alguna donación, entrega, ajuste o mínimo ahí.

### Reglas

* **Estado:** `bajo_minimo` si el disponible es menor que el mínimo; si no, `disponible`
  (también cuando no hay mínimo definido).
* **Prioridad de reposición:** `alta` si el disponible es menos del 50 % del mínimo; `media`
  entre el 50 % y el 99 %.
* **Ajustar inventario:** el admin envía la **nueva existencia contada** y el servidor calcula la
  diferencia. En la misma operación puede cambiar el mínimo del recurso.
* Solo el **admin del centro** cambia mínimos y hace ajustes.
* El catálogo de recursos lo crea el **superadmin**.

### Quién usa cada endpoint

* **App móvil:** inventario, faltantes, resumen, actividad, ajustes y mínimos.
* **Otras APIs (con `X-Service-Key`):** Donaciones y Entregas llaman a `GET /recursos`;
  Entregas también llama a `GET /centros/{id}/inventario` para validar el disponible.

### Errores

Los errores responden con el cuerpo `{"detail": "mensaje"}` (en los `422`, `detail` es una lista con los campos inválidos).
"""

app = FastAPI(
    title="API de Inventario · SENTIR",
    version="1.0.0",
    description=DESCRIPCION,
    telemetry={"logs": False},
    openapi_tags=[
        {"name": "Recursos", "description": "Catálogo de recursos (arroz, leche, mantas...)."},
        {"name": "Inventario", "description": "Existencias, faltantes, mínimos y ajustes de un centro."},
        {"name": "Actividad", "description": "Resumen del centro e historial de movimientos."},
        {"name": "Salud", "description": "Estado del servicio."},
    ],
)

app.add_middleware(CORSMiddleware, allow_origins=ORIGENES, allow_methods=["*"], allow_headers=["*"])


# ----------------------------------------------------------------------
# Esquemas
# ----------------------------------------------------------------------
class RecursoCrear(BaseModel):
    nombre: str = Field(..., min_length=2, max_length=80, examples=["Arroz"])
    categoria: str = Field(..., min_length=2, max_length=40, examples=["Alimentos"],
                           description="Por ejemplo Alimentos, Higiene o Abrigo")
    unidad: str = Field(..., min_length=1, max_length=20, examples=["kg"],
                        description="Por ejemplo kg, L, ud o kits")


class Recurso(RecursoCrear):
    id_recurso: int = Field(..., examples=[3])


class ItemInventario(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    nombre: str = Field(..., examples=["Arroz"])
    categoria: str = Field(..., examples=["Alimentos"])
    unidad: str = Field(..., examples=["kg"])
    disponible: int = Field(..., description="Existencias actuales", examples=[120])
    minimo: Optional[int] = Field(None, description="null si el admin no definió un mínimo", examples=[50])
    faltante: Optional[int] = Field(None, description="null si no hay mínimo", examples=[0])
    estado: Estado = Field(..., examples=["disponible"])


class PaginaInventario(BaseModel):
    id_centro: int = Field(..., examples=[12])
    total: int = Field(..., description="Recursos que cumplen el filtro", examples=[12])
    page: int = Field(..., examples=[1])
    size: int = Field(..., examples=[100])
    items: list[ItemInventario]


class Faltante(BaseModel):
    id_recurso: int = Field(..., examples=[2])
    nombre: str = Field(..., examples=["Leche"])
    unidad: str = Field(..., examples=["L"])
    disponible: int = Field(..., examples=[12])
    minimo: int = Field(..., examples=[30])
    faltante: int = Field(..., examples=[18])
    prioridad: Prioridad = Field(..., examples=["alta"])


class RespuestaFaltantes(BaseModel):
    id_centro: int = Field(..., examples=[12])
    total: int = Field(..., description="Recursos por reponer", examples=[3])
    items: list[Faltante]


class MinimoEntrada(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    minimo: int = Field(..., ge=0, description="Cantidad mínima deseada (0 o más)", examples=[50])


class MinimosCrear(BaseModel):
    items: list[MinimoEntrada] = Field(..., min_length=1)


class MinimosRespuesta(BaseModel):
    id_centro: int = Field(..., examples=[12])
    items: list[MinimoEntrada]


class AjusteCrear(BaseModel):
    id_recurso: int = Field(..., examples=[3])
    tipo: Literal["conteo_fisico"] = Field("conteo_fisico", description="Por ahora solo 'Corregir por conteo físico'")
    nueva_existencia: int = Field(..., description="Existencia contada (0 o más)", examples=[118])
    minimo: Optional[int] = Field(None, ge=0, description="Si se envía, también cambia el mínimo del recurso",
                                  examples=[50])
    motivo: Optional[str] = Field(None, max_length=300, description="Obligatorio",
                                  examples=["Diferencia de 2 kg al verificar el peso de los sacos en bodega."])


class AjusteRespuesta(BaseModel):
    id_ajuste: Optional[int] = Field(None, description="null si solo cambió el mínimo", examples=[1])
    cantidad: int = Field(..., description="Diferencia con signo", examples=[-2])
    disponible_anterior: int = Field(..., examples=[120])
    disponible_nuevo: int = Field(..., examples=[118])
    minimo: Optional[int] = Field(None, description="Mínimo vigente del recurso", examples=[50])


class SobreMinimo(BaseModel):
    cuantos: int = Field(..., examples=[9])
    de: int = Field(..., examples=[12])
    porcentaje: int = Field(..., examples=[75])


class ResumenCentro(BaseModel):
    id_centro: int = Field(..., examples=[12])
    mes: Optional[str] = Field(None, description="Mes de las cifras de recepciones y entregas", examples=["2026-10"])
    recursos: int = Field(..., description="Recursos distintos en el inventario", examples=[12])
    recepciones: int = Field(..., examples=[18])
    entregas: int = Field(..., examples=[25])
    faltantes: int = Field(..., description="Recursos bajo el mínimo", examples=[3])
    sobre_minimo: SobreMinimo


class MovimientoActividad(BaseModel):
    codigo: str = Field(..., examples=["ENT-025"])
    tipo: Literal["entrada", "salida", "ajuste"] = Field(..., examples=["salida"])
    titulo: str = Field(..., examples=["Hogar San José"])
    detalle: str = Field(..., examples=["-15 kg Arroz · -6 kits Kits de aseo"])
    fecha: str = Field(..., examples=["2026-10-07"])
    hora: str = Field(..., examples=["10:35:00"])


class PaginaActividad(BaseModel):
    total: int = Field(..., examples=[43])
    page: int = Field(..., examples=[1])
    size: int = Field(..., examples=[3])
    items: list[MovimientoActividad]


class Salud(BaseModel):
    servicio: str = Field(..., examples=["api-inventario"])
    estado: str = Field(..., examples=["ok"])
    docs: str = Field(..., examples=["/docs"])


IdCentro = Path(..., description="Id del centro", examples=[12])
IdRecurso = Path(..., description="Id del recurso", examples=[3])
R404_CENTRO = {404: err("El centro no existe", "El centro 99 no existe")}


# ----------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------
def centro_o_404(id_centro: int) -> dict:
    try:
        centro = clientes.obtener_centro(id_centro)
    except ErrorServicio as e:
        raise error_503(e)
    if centro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El centro {id_centro} no existe")
    return centro


def exigir_admin(actor: auth.Actor, centro: dict, accion: str) -> None:
    if not auth.es_admin_de(actor, centro):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Solo el admin de este centro puede {accion}.")


def exigir_admin_o_superadmin(actor: auth.Actor, centro: dict) -> None:
    if actor.rol != "superadmin" and not auth.es_admin_de(actor, centro):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Solo el admin de este centro puede ver esta información.")


def catalogo() -> dict:
    return {r["id_recurso"]: r for r in recursos.listar()}


def cargar_inventario(id_centro: int) -> list:
    """Existencias de un centro: donaciones − entregas + ajustes, con su mínimo."""
    try:
        donado = clientes.totales_donados(id_centro)
        entregado = clientes.totales_entregados(id_centro)
    except ErrorServicio as e:
        raise error_503(e)
    suma_ajustes: dict = {}
    for a in ajustes.listar({"id_centro": id_centro}):
        suma_ajustes[a["id_recurso"]] = suma_ajustes.get(a["id_recurso"], 0) + a["cantidad"]
    mins = {m["id_recurso"]: m["cantidad_minima"] for m in minimos.listar({"id_centro": id_centro})}
    return calculos.construir_inventario(catalogo(), donado, entregado, suma_ajustes, mins)


# ----------------------------------------------------------------------
# Salud
# ----------------------------------------------------------------------
@app.get("/", response_model=Salud, tags=["Salud"], summary="Estado del servicio")
def raiz():
    """Responde `ok` si el servicio está en línea. Render lo usa como health check."""
    return {"servicio": "api-inventario", "estado": "ok", "docs": "/docs"}


@app.get("/salud", tags=["Salud"], summary="Salud propia y de las APIs de las que depende")
def salud():
    """Indica si las APIs de Centros, Donaciones y Entregas responden desde este servicio."""
    return {"servicio": "api-inventario", "estado": "ok", **clientes.salud_dependencias()}


# ----------------------------------------------------------------------
# Recursos
# ----------------------------------------------------------------------
@app.get("/recursos", response_model=list[Recurso], tags=["Recursos"],
         summary="Listar el catálogo de recursos", responses={**R401, **R403})
def listar_recursos(
    categoria: Optional[str] = Query(None, description="Filtrar por categoría", examples=["Alimentos"]),
    q: Optional[str] = Query(None, description="Texto que debe contener el nombre", examples=["arr"]),
    actor: auth.Actor = Depends(auth.requiere(*TODOS)),
):
    """Catálogo completo, ordenado por nombre. Lo usan la app (para armar el formulario de donación)
    y las APIs de Donaciones y Entregas (para comprobar que un recurso existe)."""
    filas = recursos.listar(orden="nombre")
    if categoria:
        filas = [r for r in filas if r["categoria"].casefold() == categoria.strip().casefold()]
    if q:
        filas = [r for r in filas if q.strip().casefold() in r["nombre"].casefold()]
    return filas


@app.get("/recursos/{id_recurso}", response_model=Recurso, tags=["Recursos"],
         summary="Consultar un recurso",
         responses={**R401, **R403, 404: err("El recurso no existe", "El recurso 99 no existe")})
def obtener_recurso(id_recurso: int = IdRecurso, actor: auth.Actor = Depends(auth.requiere(*TODOS))):
    """Devuelve nombre, categoría y unidad de un recurso."""
    recurso = recursos.obtener(id_recurso)
    if not recurso:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El recurso {id_recurso} no existe")
    return recurso


@app.post("/recursos", response_model=Recurso, status_code=status.HTTP_201_CREATED, tags=["Recursos"],
          summary="Crear un recurso",
          responses={**R401, **R403, 409: err("Ya existe un recurso con ese nombre", "Ya existe el recurso Arroz")})
def crear_recurso(datos: RecursoCrear, actor: auth.Actor = Depends(auth.requiere("superadmin"))):
    """Solo el **superadmin**. El nombre no puede repetirse (sin distinguir mayúsculas)."""
    nombre = datos.nombre.strip()
    if any(r["nombre"].casefold() == nombre.casefold() for r in recursos.listar()):
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe el recurso {nombre}")
    try:
        return recursos.crear({"nombre": nombre, "categoria": datos.categoria.strip(),
                               "unidad": datos.unidad.strip()})
    except ConflictoUnico:
        raise HTTPException(status.HTTP_409_CONFLICT, f"Ya existe el recurso {nombre}")


# ----------------------------------------------------------------------
# Inventario de un centro
# ----------------------------------------------------------------------
@app.get("/centros/{id_centro}/inventario", response_model=PaginaInventario, tags=["Inventario"],
         summary="Inventario de un centro", responses={**R401, **R403, **R404_CENTRO, **R503})
def inventario_del_centro(
    id_centro: int = IdCentro,
    categoria: Optional[str] = Query(None, description="Alimentos, Higiene, Abrigo...", examples=["Alimentos"]),
    q: Optional[str] = Query(None, description="Buscar por nombre", examples=["arr"]),
    page: int = Query(1, ge=1, description="Página (desde 1)"),
    size: int = Query(100, ge=1, le=500, description="Elementos por página"),
    actor: auth.Actor = Depends(auth.requiere(*TODOS)),
):
    """Existencias de cada recurso del centro: disponible, mínimo, faltante y estado
    (`disponible` o `bajo_minimo`), ordenadas por nombre. Cualquier usuario autenticado puede verlo
    (los donantes ven qué le falta a un centro).

    Si pide datos a la API de Donaciones o a la de Entregas y alguna no responde, devuelve `503`
    en vez de cifras incompletas."""
    centro_o_404(id_centro)
    items = cargar_inventario(id_centro)
    if categoria:
        items = [i for i in items if i["categoria"].casefold() == categoria.strip().casefold()]
    if q:
        items = [i for i in items if q.strip().casefold() in i["nombre"].casefold()]
    return {"id_centro": id_centro, **paginar(items, page, size)}


@app.get("/centros/{id_centro}/faltantes", response_model=RespuestaFaltantes, tags=["Inventario"],
         summary="Recursos faltantes de un centro", responses={**R401, **R403, **R404_CENTRO, **R503})
def faltantes_del_centro(id_centro: int = IdCentro, actor: auth.Actor = Depends(auth.requiere(*TODOS))):
    """Recursos cuyo disponible está bajo el mínimo, con su prioridad de reposición
    (`alta` si es menos del 50 % del mínimo, `media` entre 50 % y 99 %). Primero las altas."""
    centro_o_404(id_centro)
    items = calculos.lista_faltantes(cargar_inventario(id_centro))
    return {"id_centro": id_centro, "total": len(items), "items": items}


@app.put("/centros/{id_centro}/minimos", response_model=MinimosRespuesta, tags=["Inventario"],
         summary="Definir los mínimos de un centro",
         responses={**R401, **R403, **R404_CENTRO, **R503,
                    400: err("Recurso repetido en la lista", "El recurso 3 está repetido; envíalo una sola vez"),
                    404: err("El centro o un recurso no existe", "El recurso 99 no existe")})
def definir_minimos(datos: MinimosCrear, id_centro: int = IdCentro,
                    actor: auth.Actor = Depends(auth.requiere("admin"))):
    """Solo el **admin de ese centro**. Fija el mínimo de uno o varios recursos de una vez
    (si el recurso ya tenía mínimo, se reemplaza). Define cuándo el centro considera que tiene suficiente."""
    centro = centro_o_404(id_centro)
    exigir_admin(actor, centro, "definir sus mínimos")
    vistos: set = set()
    for it in datos.items:
        if it.id_recurso in vistos:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"El recurso {it.id_recurso} está repetido; envíalo una sola vez")
        vistos.add(it.id_recurso)
        if recursos.obtener(it.id_recurso) is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, f"El recurso {it.id_recurso} no existe")
    for it in datos.items:
        minimos.upsert({"id_centro": id_centro, "id_recurso": it.id_recurso, "cantidad_minima": it.minimo},
                       ("id_centro", "id_recurso"))
    return {"id_centro": id_centro, "items": [{"id_recurso": i.id_recurso, "minimo": i.minimo} for i in datos.items]}


@app.post("/centros/{id_centro}/ajustes", response_model=AjusteRespuesta, status_code=status.HTTP_201_CREATED,
          tags=["Inventario"], summary="Ajustar el inventario de un recurso",
          responses={**R401, **R403, **R503,
                     400: err("Falta el motivo, la existencia es negativa o no hay cambios",
                              "El motivo del ajuste es obligatorio"),
                     404: err("El centro o el recurso no existe", "El recurso 99 no existe")})
def ajustar_inventario(datos: AjusteCrear, id_centro: int = IdCentro,
                       actor: auth.Actor = Depends(auth.requiere("admin"))):
    """Solo el **admin de ese centro**. Pantalla *Ajustar inventario*.

    El admin envía la **nueva existencia** contada (`nueva_existencia`) y el servidor calcula la
    diferencia contra el disponible actual: si había 120 kg y cuenta 118, se guarda un ajuste de −2.
    Opcionalmente cambia también el mínimo del recurso (`minimo`).

    El ajuste queda registrado en el historial de actividad. Si no cambia ni la existencia ni el mínimo,
    responde 400."""
    motivo = (datos.motivo or "").strip()
    if not motivo:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "El motivo del ajuste es obligatorio")
    if datos.nueva_existencia < 0:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La nueva existencia no puede ser negativa")
    centro = centro_o_404(id_centro)
    exigir_admin(actor, centro, "ajustar su inventario")
    if recursos.obtener(datos.id_recurso) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"El recurso {datos.id_recurso} no existe")

    items = cargar_inventario(id_centro)
    actual_item = next((i for i in items if i["id_recurso"] == datos.id_recurso), None)
    anterior = actual_item["disponible"] if actual_item else 0
    diferencia = datos.nueva_existencia - anterior
    if diferencia == 0 and datos.minimo is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "No hay cambios: la existencia contada es igual al disponible y no se envió un mínimo nuevo")

    id_ajuste = None
    if diferencia != 0:
        fecha, hora = fecha_hora_actual()
        ajuste = ajustes.crear({"id_centro": id_centro, "id_recurso": datos.id_recurso, "tipo": datos.tipo,
                                "cantidad": diferencia, "motivo": motivo, "id_admin": actor.id,
                                "fecha": fecha, "hora": hora})
        id_ajuste = ajuste["id_ajuste"]
    minimo_vigente = actual_item["minimo"] if actual_item else None
    if datos.minimo is not None:
        minimos.upsert({"id_centro": id_centro, "id_recurso": datos.id_recurso, "cantidad_minima": datos.minimo},
                       ("id_centro", "id_recurso"))
        minimo_vigente = datos.minimo
    log.info("Ajuste en el centro %s, recurso %s: %+d (admin %s)", id_centro, datos.id_recurso, diferencia, actor.id)
    return {"id_ajuste": id_ajuste, "cantidad": diferencia, "disponible_anterior": anterior,
            "disponible_nuevo": datos.nueva_existencia, "minimo": minimo_vigente}


# ----------------------------------------------------------------------
# Resumen y actividad
# ----------------------------------------------------------------------
@app.get("/centros/{id_centro}/resumen", response_model=ResumenCentro, tags=["Actividad"],
         summary="Resumen del centro", responses={**R401, **R403, **R404_CENTRO, **R503})
def resumen_del_centro(
    id_centro: int = IdCentro,
    mes: Optional[str] = Query(None, description="Mes en formato AAAA-MM para recepciones y entregas",
                               examples=["2026-10"]),
    actor: auth.Actor = Depends(auth.requiere("admin", "superadmin")),
):
    """Cifras de las pantallas *Inicio* y *Actividad del centro*: recursos, recepciones, entregas,
    faltantes y recursos sobre el mínimo. Si se envía `mes`, las recepciones y las entregas son de
    ese mes; si no, son el total. Solo el admin del centro o el superadmin."""
    filtros_mes(mes)  # valida el formato antes de llamar a otras APIs
    centro = centro_o_404(id_centro)
    exigir_admin_o_superadmin(actor, centro)
    items = cargar_inventario(id_centro)
    try:
        recepciones = len(clientes.movimientos_donaciones(id_centro, mes))
        entregas = len(clientes.movimientos_entregas(id_centro, mes))
    except ErrorServicio as e:
        raise error_503(e)
    return {"id_centro": id_centro, "mes": mes, "recepciones": recepciones, "entregas": entregas,
            **calculos.estadisticas(items)}


@app.get("/centros/{id_centro}/actividad", response_model=PaginaActividad, tags=["Actividad"],
         summary="Historial de movimientos del centro", responses={**R401, **R403, **R404_CENTRO, **R503})
def actividad_del_centro(
    id_centro: int = IdCentro,
    mes: Optional[str] = Query(None, description="Mes en formato AAAA-MM", examples=["2026-10"]),
    tipo: Optional[Literal["entradas", "salidas", "ajustes"]] = Query(None, description="Filtrar por tipo"),
    page: int = Query(1, ge=1, description="Página (desde 1)"),
    size: int = Query(20, ge=1, le=100, description="Elementos por página"),
    actor: auth.Actor = Depends(auth.requiere("admin", "superadmin")),
):
    """Historial que une las **recepciones** (entradas), las **entregas** (salidas) y los **ajustes**,
    de lo más reciente a lo más antiguo. Cada movimiento trae código, título y detalle listos para mostrar.
    Solo el admin del centro o el superadmin."""
    rango = filtros_mes(mes)
    centro = centro_o_404(id_centro)
    exigir_admin_o_superadmin(actor, centro)
    cat = catalogo()
    movs: list = []
    try:
        if tipo in (None, "entradas"):
            for d in clientes.movimientos_donaciones(id_centro, mes):
                movs.append({"codigo": d["codigo"], "tipo": "entrada", "titulo": d["titulo"],
                             "detalle": calculos.detalle_lineas(d["items"], cat, "+"),
                             "fecha": d["fecha"], "hora": d["hora"], "creado_en": d.get("creado_en")})
        if tipo in (None, "salidas"):
            for e in clientes.movimientos_entregas(id_centro, mes):
                movs.append({"codigo": e["codigo"], "tipo": "salida", "titulo": e["titulo"],
                             "detalle": calculos.detalle_lineas(e["items"], cat, "-"),
                             "fecha": e["fecha"], "hora": e["hora"], "creado_en": e.get("creado_en")})
    except ErrorServicio as e:
        raise error_503(e)
    if tipo in (None, "ajustes"):
        for a in ajustes.listar([("id_centro", "eq", id_centro)] + rango):
            r = cat.get(a["id_recurso"], {"nombre": f"Recurso {a['id_recurso']}", "unidad": ""})
            movs.append({"codigo": codigo("AJU", a["id_ajuste"]), "tipo": "ajuste", "titulo": r["nombre"],
                         "detalle": calculos.detalle_ajuste(a["cantidad"], r, a["motivo"]),
                         "fecha": a["fecha"], "hora": a["hora"], "creado_en": a.get("creado_en")})
    movs.sort(key=lambda m: (calculos.instante(m), m["codigo"]), reverse=True)
    return paginar(movs, page, size)
