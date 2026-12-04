"""Clientes HTTP hacia otras APIs.

Inventario no guarda existencias: se las pide a Donaciones y a Entregas (totales y movimientos)
y le pregunta a Centros si el centro existe y quién es su admin.
"""
from typing import Optional

from servicios_http import ClienteServicio

centros = ClienteServicio("API de Centros", "CENTROS_API_URL", "http://localhost:8002")
donaciones = ClienteServicio("API de Donaciones", "DONACIONES_API_URL", "http://localhost:8003")
entregas = ClienteServicio("API de Entregas", "ENTREGAS_API_URL", "http://localhost:8004")


def obtener_centro(id_centro: int) -> Optional[dict]:
    """GET /centros/{id}. None si no existe. Puede lanzar ErrorServicio."""
    return centros.obtener_json(f"/centros/{id_centro}")


def totales_donados(id_centro: int) -> dict[int, int]:
    """{id_recurso: total donado} (GET /donaciones/resumen). Puede lanzar ErrorServicio."""
    lista = donaciones.obtener_json("/donaciones/resumen", params={"centro": id_centro}) or []
    return {f["id_recurso"]: f["total"] for f in lista}


def totales_entregados(id_centro: int) -> dict[int, int]:
    """{id_recurso: total entregado} (GET /entregas/resumen). Puede lanzar ErrorServicio."""
    lista = entregas.obtener_json("/entregas/resumen", params={"centro": id_centro}) or []
    return {f["id_recurso"]: f["total"] for f in lista}


def movimientos_donaciones(id_centro: int, mes: Optional[str] = None) -> list[dict]:
    return donaciones.obtener_json("/donaciones/movimientos",
                                   params={"centro": id_centro, "mes": mes}) or []


def movimientos_entregas(id_centro: int, mes: Optional[str] = None) -> list[dict]:
    return entregas.obtener_json("/entregas/movimientos",
                                 params={"centro": id_centro, "mes": mes}) or []


def salud_dependencias() -> dict:
    return {"api_centros": centros.salud(), "api_donaciones": donaciones.salud(),
            "api_entregas": entregas.salud()}
