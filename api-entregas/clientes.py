"""Clientes HTTP hacia otras APIs.

Entregas pregunta a Centros por el centro del admin, a Inventario por el catálogo de recursos y
por el disponible (para no entregar más de lo que hay) y a Usuarios por los nombres.
"""
from typing import Optional

from servicios_http import ClienteServicio, ErrorServicio

centros = ClienteServicio("API de Centros", "CENTROS_API_URL", "http://localhost:8002")
inventario = ClienteServicio("API de Inventario", "INVENTARIO_API_URL", "http://localhost:8005")
usuarios = ClienteServicio("API de Usuarios", "USUARIOS_API_URL", "http://localhost:8001")


def obtener_centro(id_centro: int) -> Optional[dict]:
    """GET /centros/{id}. None si no existe. Puede lanzar ErrorServicio."""
    return centros.obtener_json(f"/centros/{id_centro}")


def centro_de_admin(admin_id: int) -> Optional[dict]:
    """Centro que administra un usuario (GET /centros?id_admin=), o None si no tiene."""
    lista = centros.obtener_json("/centros", params={"id_admin": admin_id}) or []
    return obtener_centro(lista[0]["id_centro"]) if lista else None


def catalogo_recursos() -> dict[int, dict]:
    """GET /recursos de Inventario, como {id_recurso: recurso}. Puede lanzar ErrorServicio."""
    lista = inventario.obtener_json("/recursos") or []
    return {r["id_recurso"]: r for r in lista}


def disponibles(id_centro: int) -> dict[int, int]:
    """Disponible por recurso en un centro: {id_recurso: cantidad}.
    Un recurso que no aparece tiene disponible 0. Puede lanzar ErrorServicio."""
    datos = inventario.obtener_json(f"/centros/{id_centro}/inventario", params={"size": 500})
    if datos is None:
        raise ErrorServicio(f"{inventario.nombre} no encontró el inventario del centro {id_centro}")
    return {i["id_recurso"]: i["disponible"] for i in datos["items"]}


# Los nombres casi no cambian: se recuerdan para no llamar a Usuarios en cada fila.
_nombres: dict[int, str] = {}


def nombre_usuario(usuario_id: Optional[int]) -> Optional[str]:
    """Nombre del usuario, o None si no existe o la API de Usuarios no responde."""
    if usuario_id is None:
        return None
    if usuario_id in _nombres:
        return _nombres[usuario_id]
    try:
        usuario = usuarios.obtener_json(f"/usuarios/{usuario_id}")
    except ErrorServicio:
        return None
    if not usuario:
        return None
    _nombres[usuario_id] = usuario["nombre"]
    return usuario["nombre"]


def salud_dependencias() -> dict:
    return {"api_centros": centros.salud(), "api_inventario": inventario.salud(),
            "api_usuarios": usuarios.salud()}
