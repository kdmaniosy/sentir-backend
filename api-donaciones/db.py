"""Acceso a datos de la API de Donaciones.

Es la única dueña de las tablas `donaciones` y `donacion_items`.
`id_centro`, `id_donante`, `recibido_por` e `id_recurso` no tienen llave foránea:
cada servicio es dueño de sus datos y esas referencias se validan por HTTP.
"""
from repo import ConflictoUnico, crear_backend  # noqa: F401

backend = crear_backend()

donaciones = backend.tabla("donaciones", "id_donacion", actualizado_en=False)
items = backend.tabla("donacion_items", "id_item", actualizado_en=False)

# Para no armar URLs enormes cuando se piden los ítems de muchas donaciones a la vez
LOTE = 100


def items_de(ids_donacion: list[int]) -> dict[int, list[dict]]:
    """Ítems agrupados por donación: {id_donacion: [ {id_recurso, cantidad}, ... ]}."""
    agrupados: dict[int, list[dict]] = {i: [] for i in ids_donacion}
    for inicio in range(0, len(ids_donacion), LOTE):
        lote = ids_donacion[inicio:inicio + LOTE]
        for fila in items.listar([("id_donacion", "in", lote)], orden="id_item"):
            agrupados[fila["id_donacion"]].append(
                {"id_recurso": fila["id_recurso"], "cantidad": fila["cantidad"]})
    return agrupados
