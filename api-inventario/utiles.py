"""Utilidades compartidas por las APIs de SENTIR."""
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, status
from pydantic import BaseModel, Field

# Colombia no usa horario de verano: UTC-5 todo el año.
ZONA_COLOMBIA = timezone(timedelta(hours=-5))


def fecha_hora_actual() -> tuple:
    """Fecha (AAAA-MM-DD) y hora (HH:MM:SS) del servidor en hora de Colombia."""
    ahora = datetime.now(ZONA_COLOMBIA)
    return ahora.date().isoformat(), ahora.strftime("%H:%M:%S")


def codigo(prefijo: str, numero: int) -> str:
    """Código de presentación: REC-018, ENT-025."""
    return f"{prefijo}-{numero:03d}"


class Error(BaseModel):
    detail: str = Field(..., description="Mensaje que explica el error")


def err(descripcion: str, ejemplo: str) -> dict:
    """Respuesta de error reutilizable para Swagger."""
    return {"model": Error, "description": descripcion,
            "content": {"application/json": {"example": {"detail": ejemplo}}}}


R401 = {401: err("Falta el token, es inválido o expiró",
                 "Falta el token. Envía Authorization: Bearer <token>.")}
R403 = {403: err("El rol no tiene permiso, o el admin es de otro centro",
                 "Esta operación requiere uno de estos roles: admin.")}
R503 = {503: err("Un servicio del que depende esta API no responde",
                 "No se pudo contactar a API de Centros: ...")}


def rango_mes(mes: Optional[str]) -> Optional[tuple]:
    """'2026-10' -> ('2026-10-01', '2026-11-01'). Devuelve None si no hay mes."""
    if not mes:
        return None
    m = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", mes)
    if not m:
        raise HTTPException(status.HTTP_400_BAD_REQUEST,
                            "El mes debe tener el formato AAAA-MM, por ejemplo 2026-10")
    anio, numero = int(m.group(1)), int(m.group(2))
    siguiente = (anio + 1, 1) if numero == 12 else (anio, numero + 1)
    return f"{anio:04d}-{numero:02d}-01", f"{siguiente[0]:04d}-{siguiente[1]:02d}-01"


def filtros_mes(mes: Optional[str], campo: str = "fecha") -> list:
    """Filtros de repo.py para limitar una tabla a un mes (lista vacía si no hay mes)."""
    rango = rango_mes(mes)
    if not rango:
        return []
    return [(campo, "gte", rango[0]), (campo, "lt", rango[1])]


def paginar(elementos: list, page: int, size: int) -> dict:
    inicio = (page - 1) * size
    return {"total": len(elementos), "page": page, "size": size,
            "items": elementos[inicio:inicio + size]}


def validar_items(items: list) -> list:
    """Reglas comunes a donaciones y entregas: lista no vacía, cantidades > 0, sin repetidos."""
    if not items:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "La lista de ítems no puede estar vacía")
    vistos: set = set()
    limpios = []
    for it in items:
        if it.cantidad <= 0:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"La cantidad del recurso {it.id_recurso} debe ser mayor que 0")
        if it.id_recurso in vistos:
            raise HTTPException(status.HTTP_400_BAD_REQUEST,
                                f"El recurso {it.id_recurso} está repetido; envíalo una sola vez")
        vistos.add(it.id_recurso)
        limpios.append({"id_recurso": it.id_recurso, "cantidad": it.cantidad})
    return limpios
