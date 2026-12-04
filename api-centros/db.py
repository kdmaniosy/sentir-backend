"""Acceso a datos de la API de Centros.

Es la única dueña de la tabla `centros`. `id_admin` e `id_superadmin` no tienen
llave foránea hacia `usuarios`: la existencia del admin se verifica por HTTP
contra la API de Usuarios.
"""
from repo import ConflictoUnico, crear_backend  # noqa: F401

backend = crear_backend()

# El código del centro (OC-001) es único y un admin administra un solo centro.
centros = backend.tabla("centros", "id_centro", unicos=(("codigo",), ("id_admin",)))
