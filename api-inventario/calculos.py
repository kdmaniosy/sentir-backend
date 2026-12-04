"""Cálculos del inventario. Son funciones puras (no tocan base de datos ni red),
así se pueden probar solas con tests/test_unitarias.py.

Fórmula de existencias de un recurso en un centro:

    disponible = Σ donaciones − Σ entregas + Σ ajustes

Un recurso aparece en el inventario de un centro si tiene alguna donación, entrega,
ajuste o mínimo en ese centro.
"""
from datetime import datetime, timedelta, timezone
from typing import Optional


def disponible(donado: int, entregado: int, ajustes: int) -> int:
    return donado - entregado + ajustes


def estado_y_faltante(disp: int, minimo: Optional[int]) -> tuple:
    """('disponible' | 'bajo_minimo', faltante). Sin mínimo definido no hay faltante (None)."""
    if minimo is None:
        return "disponible", None
    faltante = max(0, minimo - disp)
    return ("bajo_minimo" if disp < minimo else "disponible"), faltante


def prioridad(disp: int, minimo: Optional[int]) -> Optional[str]:
    """Prioridad de reposición, según la nota de la pantalla 'Recursos faltantes':

    * alta  : el disponible es menos del 50 % del mínimo
    * media : entre el 50 % y el 99 % del mínimo
    * None  : no falta nada (o no hay mínimo)
    """
    if minimo is None or minimo <= 0 or disp >= minimo:
        return None
    return "alta" if disp * 2 < minimo else "media"


def construir_inventario(recursos: dict, donado: dict, entregado: dict, ajustes: dict,
                         minimos: dict) -> list:
    """Arma la lista de existencias de un centro, ordenada por nombre.

    Todos los diccionarios van indexados por id_recurso:
    recursos {id: {nombre, categoria, unidad}}, y donado/entregado/ajustes/minimos {id: cantidad}.
    """
    ids = set(donado) | set(entregado) | set(ajustes) | set(minimos)
    items = []
    for id_recurso in ids:
        recurso = recursos.get(id_recurso)
        if recurso is None:      # recurso borrado del catálogo: se ignora
            continue
        disp = disponible(donado.get(id_recurso, 0), entregado.get(id_recurso, 0),
                          ajustes.get(id_recurso, 0))
        minimo = minimos.get(id_recurso)
        estado, faltante = estado_y_faltante(disp, minimo)
        items.append({
            "id_recurso": id_recurso, "nombre": recurso["nombre"], "categoria": recurso["categoria"],
            "unidad": recurso["unidad"], "disponible": disp, "minimo": minimo,
            "faltante": faltante, "estado": estado,
        })
    items.sort(key=lambda i: i["nombre"].casefold())
    return items


def lista_faltantes(items: list) -> list:
    """Recursos con faltante > 0, con su prioridad. Primero las altas y, dentro de cada
    prioridad, los más lejos de su mínimo."""
    orden = {"alta": 0, "media": 1}
    salida = []
    for i in items:
        p = prioridad(i["disponible"], i["minimo"])
        if p is None:
            continue
        salida.append({"id_recurso": i["id_recurso"], "nombre": i["nombre"], "unidad": i["unidad"],
                       "disponible": i["disponible"], "minimo": i["minimo"],
                       "faltante": i["faltante"], "prioridad": p})
    salida.sort(key=lambda f: (orden[f["prioridad"]], f["disponible"] / f["minimo"], f["nombre"].casefold()))
    return salida


def estadisticas(items: list) -> dict:
    """Cifras de la pantalla Inicio/Actividad: recursos, faltantes y 'sobre el mínimo'."""
    total = len(items)
    faltantes = sum(1 for i in items if i["estado"] == "bajo_minimo")
    sobre = total - faltantes
    porcentaje = round(100 * sobre / total) if total else 0
    return {"recursos": total, "faltantes": faltantes,
            "sobre_minimo": {"cuantos": sobre, "de": total, "porcentaje": porcentaje}}


def detalle_lineas(lineas: list, recursos: dict, signo: str) -> str:
    """'+40 kg Arroz · +12 L Leche' (signo '+') o '-15 kg Arroz · -6 kits Kits de aseo' (signo '-')."""
    partes = []
    for l in lineas:
        r = recursos.get(l["id_recurso"], {"nombre": f"Recurso {l['id_recurso']}", "unidad": ""})
        partes.append(f"{signo}{l['cantidad']} {r['unidad']} {r['nombre']}".replace("  ", " "))
    return " · ".join(partes)


def detalle_ajuste(cantidad: int, recurso: dict, motivo: str) -> str:
    return f"{cantidad:+d} {recurso['unidad']} {recurso['nombre']}: {motivo}".replace("  ", " ")


_COLOMBIA = timezone(timedelta(hours=-5))


def instante(mov: dict) -> datetime:
    """Momento exacto de un movimiento, para ordenar el historial.

    Se usa `creado_en` (con microsegundos). Así, dos movimientos del mismo segundo
    quedan en el orden real en que ocurrieron. Si falta, se usa fecha y hora (hora de Colombia).
    """
    creado = mov.get("creado_en")
    if creado:
        try:
            d = datetime.fromisoformat(creado)
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    return datetime.fromisoformat(f"{mov['fecha']}T{mov['hora']}").replace(tzinfo=_COLOMBIA)
