"""Acceso a datos de la API de Usuarios.

Es la única dueña de la tabla `usuarios` (superadmin, admin y donante).
El `id` del usuario es el mismo que otros servicios llaman id_superadmin,
id_admin o id_donante, según su rol.
"""
from repo import ConflictoUnico, crear_backend  # noqa: F401

backend = crear_backend()

# El correo es único. Se guarda siempre en minúsculas.
usuarios = backend.tabla("usuarios", "id", unicos=(("correo",),), actualizado_en=False)
