"""Clientes HTTP hacia otras APIs. La API de Centros solo habla con Usuarios."""
from typing import Optional

from servicios_http import ClienteServicio

usuarios = ClienteServicio("API de Usuarios", "USUARIOS_API_URL", "http://localhost:8001")


def obtener_usuario(usuario_id: int) -> Optional[dict]:
    """GET /usuarios/{id}. Devuelve None si no existe. Puede lanzar ErrorServicio."""
    return usuarios.obtener_json(f"/usuarios/{usuario_id}")


def salud_usuarios() -> dict:
    return usuarios.salud()
