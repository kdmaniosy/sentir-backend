"""Acceso a datos de la API de Entregas.

Es la única dueña de las tablas `entregas` y `entrega_items`.
`id_centro`, `registrado_por` e `id_recurso` no tienen llave foránea: esas referencias
se validan por HTTP contra las otras APIs.
"""
from repo import ConflictoUnico, crear_backend  # noqa: F401

backend = crear_backend()

entregas = backend.tabla("entregas", "id_entrega", actualizado_en=False)
items = backend.tabla("entrega_items", "id_item", actualizado_en=False)

# Para no armar URLs enormes cuando se piden los ítems de muchas entregas a la vez
LOTE = 100


def items_de(ids_entrega: list[int]) -> dict[int, list[dict]]:
    """Ítems agrupados por entrega: {id_entrega: [ {id_recurso, cantidad}, ... ]}."""
    agrupados: dict[int, list[dict]] = {i: [] for i in ids_entrega}
    for inicio in range(0, len(ids_entrega), LOTE):
        lote = ids_entrega[inicio:inicio + LOTE]
        for fila in items.listar([("id_entrega", "in", lote)], orden="id_item"):
            agrupados[fila["id_entrega"]].append(
                {"id_recurso": fila["id_recurso"], "cantidad": fila["cantidad"]})
    return agrupados
