"""Acceso a datos de la API de Inventario.

Es la única dueña de las tablas `recursos` (catálogo), `centro_recurso_minimo` y
`ajustes_inventario`. Las existencias NO se guardan: se calculan cada vez a partir de
las donaciones, las entregas y los ajustes (ver calculos.py).
"""
from repo import ConflictoUnico, crear_backend  # noqa: F401

backend = crear_backend()

recursos = backend.tabla("recursos", "id_recurso", unicos=(("nombre",),), actualizado_en=False)
minimos = backend.tabla("centro_recurso_minimo", "id", unicos=(("id_centro", "id_recurso"),))
ajustes = backend.tabla("ajustes_inventario", "id_ajuste", actualizado_en=False)

# Catálogo inicial (el mismo que crea database/schema.sql en Supabase).
CATALOGO_INICIAL = [
    {"nombre": "Arroz", "categoria": "Alimentos", "unidad": "kg"},
    {"nombre": "Leche", "categoria": "Alimentos", "unidad": "L"},
    {"nombre": "Jabón", "categoria": "Higiene", "unidad": "ud"},
    {"nombre": "Kits de aseo", "categoria": "Higiene", "unidad": "kits"},
    {"nombre": "Mantas", "categoria": "Abrigo", "unidad": "ud"},
]

if backend.memoria:
    for r in CATALOGO_INICIAL:
        recursos.crear(r)
