"""Pruebas unitarias: no necesitan levantar las APIs ni internet.

Cubren la lógica que no depende de FastAPI:
* calculos.py   -> existencias, estado, faltantes, prioridad y textos de la actividad
* claves.py     -> hash de contraseñas
* repo.py       -> acceso a datos en memoria (filtros, únicos, upsert)

Cómo correrlas:   pytest tests/test_unitarias.py -v      (o:  python tests/test_unitarias.py)
"""
import sys
import traceback
from datetime import timezone
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
for carpeta in ("api-inventario", "api-usuarios", "_comun"):
    sys.path.insert(0, str(RAIZ / carpeta))

import calculos  # noqa: E402
import claves  # noqa: E402
import repo  # noqa: E402

CATALOGO = {
    1: {"nombre": "Arroz", "categoria": "Alimentos", "unidad": "kg"},
    2: {"nombre": "Leche", "categoria": "Alimentos", "unidad": "L"},
    3: {"nombre": "Jabón", "categoria": "Higiene", "unidad": "ud"},
    4: {"nombre": "Mantas", "categoria": "Abrigo", "unidad": "ud"},
}


# ----------------------------------------------------------------------
# calculos.py
# ----------------------------------------------------------------------
def test_disponible_suma_donaciones_resta_entregas_y_suma_ajustes():
    assert calculos.disponible(135, 15, -2) == 118
    assert calculos.disponible(0, 0, 0) == 0


def test_estado_y_faltante():
    assert calculos.estado_y_faltante(120, 50) == ("disponible", 0)
    assert calculos.estado_y_faltante(50, 50) == ("disponible", 0)     # justo en el mínimo: suficiente
    assert calculos.estado_y_faltante(12, 30) == ("bajo_minimo", 18)
    assert calculos.estado_y_faltante(12, None) == ("disponible", None)  # sin mínimo no hay faltante


def test_prioridad_segun_la_nota_de_la_pantalla():
    # Ejemplos de la pantalla "Recursos faltantes"
    assert calculos.prioridad(6, 20) == "alta"     # jabón: 30 %
    assert calculos.prioridad(12, 30) == "alta"    # leche: 40 %
    assert calculos.prioridad(8, 15) == "media"    # mantas: 53 %
    # Bordes
    assert calculos.prioridad(10, 20) == "media"   # justo 50 %: ya no es alta
    assert calculos.prioridad(9, 20) == "alta"     # 45 %
    assert calculos.prioridad(19, 20) == "media"   # 95 %
    assert calculos.prioridad(20, 20) is None      # alcanza el mínimo
    assert calculos.prioridad(5, None) is None
    assert calculos.prioridad(0, 0) is None


def construir_ejemplo():
    donado = {1: 135, 2: 12, 3: 6, 4: 8}
    entregado = {1: 15}
    ajustes = {1: -2}
    minimos = {1: 50, 2: 30, 3: 20, 4: 15}
    return calculos.construir_inventario(CATALOGO, donado, entregado, ajustes, minimos)


def test_construir_inventario_ordena_por_nombre_y_calcula():
    items = construir_ejemplo()
    assert [i["nombre"] for i in items] == ["Arroz", "Jabón", "Leche", "Mantas"]
    arroz = items[0]
    assert (arroz["disponible"], arroz["minimo"], arroz["faltante"], arroz["estado"]) == (118, 50, 0, "disponible")
    leche = items[2]
    assert (leche["disponible"], leche["faltante"], leche["estado"]) == (12, 18, "bajo_minimo")


def test_un_recurso_sin_movimientos_ni_minimo_no_aparece():
    items = calculos.construir_inventario(CATALOGO, {1: 5}, {}, {}, {})
    assert [i["id_recurso"] for i in items] == [1]


def test_un_recurso_solo_con_minimo_aparece_con_cero():
    items = calculos.construir_inventario(CATALOGO, {}, {}, {}, {2: 30})
    assert items[0]["disponible"] == 0 and items[0]["faltante"] == 30


def test_un_recurso_borrado_del_catalogo_se_ignora():
    assert calculos.construir_inventario(CATALOGO, {99: 5}, {}, {}, {}) == []


def test_lista_de_faltantes_ordena_por_prioridad():
    falt = calculos.lista_faltantes(construir_ejemplo())
    assert [(f["nombre"], f["prioridad"], f["faltante"]) for f in falt] == [
        ("Jabón", "alta", 14), ("Leche", "alta", 18), ("Mantas", "media", 7)]
    # Jabón (30 %) va antes que Leche (40 %): primero el más lejos de su mínimo


def test_estadisticas_como_en_la_pantalla_de_actividad():
    # 12 recursos, 3 bajo el mínimo -> "9 de 12 · 75 %"
    items = [{"estado": "bajo_minimo"}] * 3 + [{"estado": "disponible"}] * 9
    assert calculos.estadisticas(items) == {
        "recursos": 12, "faltantes": 3, "sobre_minimo": {"cuantos": 9, "de": 12, "porcentaje": 75}}
    assert calculos.estadisticas([])["sobre_minimo"] == {"cuantos": 0, "de": 0, "porcentaje": 0}


def test_textos_de_la_actividad():
    lineas = [{"id_recurso": 1, "cantidad": 40}, {"id_recurso": 2, "cantidad": 12}]
    assert calculos.detalle_lineas(lineas, CATALOGO, "+") == "+40 kg Arroz · +12 L Leche"
    assert calculos.detalle_lineas(lineas[:1], CATALOGO, "-") == "-40 kg Arroz"
    assert calculos.detalle_ajuste(-2, CATALOGO[1], "Conteo") == "-2 kg Arroz: Conteo"
    assert calculos.detalle_ajuste(5, CATALOGO[1], "Conteo") == "+5 kg Arroz: Conteo"


def test_instante_ordena_por_microsegundos_y_tiene_zona_horaria():
    a = {"creado_en": "2026-10-07T15:35:00.100000+00:00", "fecha": "2026-10-07", "hora": "10:35:00"}
    b = {"creado_en": "2026-10-07T15:35:00.900000+00:00", "fecha": "2026-10-07", "hora": "10:35:00"}
    assert calculos.instante(b) > calculos.instante(a)
    sin_marca = {"fecha": "2026-10-07", "hora": "10:35:00"}
    assert calculos.instante(sin_marca).utcoffset().total_seconds() == -5 * 3600
    # 10:35 en Colombia son las 15:35 UTC
    assert calculos.instante(sin_marca).astimezone(timezone.utc).hour == 15


# ----------------------------------------------------------------------
# claves.py
# ----------------------------------------------------------------------
def test_la_clave_se_guarda_con_hash_y_se_verifica():
    h = claves.hashear("Clave-segura-123")
    assert "Clave-segura-123" not in h and h.startswith("pbkdf2_sha256$")
    assert claves.verificar("Clave-segura-123", h)
    assert not claves.verificar("otra-clave-123", h)


def test_dos_hash_de_la_misma_clave_son_distintos():
    assert claves.hashear("Clave-segura-123") != claves.hashear("Clave-segura-123")


def test_un_hash_malformado_no_rompe():
    assert not claves.verificar("x", "no-es-un-hash")
    assert not claves.verificar("x", "")
    assert not claves.verificar("x", "md5$1$ab$cd")


# ----------------------------------------------------------------------
# repo.py (modo memoria)
# ----------------------------------------------------------------------
def tabla_prueba(**kw):
    backend = repo.Backend.__new__(repo.Backend)
    backend.memoria, backend.client = True, None
    return backend.tabla("t", "id", **kw)


def test_repo_crear_obtener_actualizar_eliminar():
    t = tabla_prueba()
    fila = t.crear({"nombre": "a"})
    assert fila["id"] == 1 and "creado_en" in fila and "actualizado_en" in fila
    assert t.obtener(1)["nombre"] == "a"
    assert t.actualizar(1, {"nombre": "b"})["nombre"] == "b"
    assert t.actualizar(99, {"nombre": "x"}) is None
    assert t.eliminar(1) and not t.eliminar(1) and t.obtener(1) is None


def test_repo_filtros_y_orden():
    t = tabla_prueba(actualizado_en=False)
    for n, fecha in ((1, "2026-09-30"), (2, "2026-10-01"), (3, "2026-10-31"), (4, "2026-11-01")):
        t.crear({"n": n, "fecha": fecha})
    octubre = t.listar([("fecha", "gte", "2026-10-01"), ("fecha", "lt", "2026-11-01")], orden="n", desc=True)
    assert [f["n"] for f in octubre] == [3, 2]
    assert [f["n"] for f in t.listar([("n", "in", [1, 4])])] == [1, 4]
    assert [f["n"] for f in t.listar([("n", "neq", 1)], limite=2)] == [2, 3]
    assert t.listar({"n": 3})[0]["fecha"] == "2026-10-31"


def test_repo_valores_unicos():
    t = tabla_prueba(unicos=(("correo",), ("a", "b")))
    t.crear({"correo": "x@x.co", "a": 1, "b": 1})
    for repetido in ({"correo": "x@x.co", "a": 2, "b": 2}, {"correo": "y@x.co", "a": 1, "b": 1}):
        try:
            t.crear(repetido)
            raise AssertionError("debió lanzar ConflictoUnico")
        except repo.ConflictoUnico:
            pass
    otro = t.crear({"correo": "y@x.co", "a": 1, "b": 2})
    try:
        t.actualizar(otro["id"], {"correo": "x@x.co"})
        raise AssertionError("debió lanzar ConflictoUnico")
    except repo.ConflictoUnico:
        pass
    t.actualizar(otro["id"], {"correo": "y@x.co"})   # dejarlo igual no es un conflicto consigo mismo


def test_repo_upsert_reemplaza_en_vez_de_duplicar():
    t = tabla_prueba(unicos=(("c", "r"),))
    t.upsert({"c": 1, "r": 1, "minimo": 50}, ("c", "r"))
    t.upsert({"c": 1, "r": 1, "minimo": 55}, ("c", "r"))
    t.upsert({"c": 1, "r": 2, "minimo": 10}, ("c", "r"))
    assert len(t.listar()) == 2 and t.listar({"r": 1})[0]["minimo"] == 55


def test_repo_sin_credenciales_falla_con_un_mensaje_claro():
    import os
    previo = {k: os.environ.pop(k, None) for k in ("DB_MODE", "SUPABASE_URL", "SUPABASE_KEY")}
    try:
        try:
            repo.Backend()
            raise AssertionError("debió lanzar RuntimeError")
        except RuntimeError as e:
            assert "SUPABASE_URL" in str(e)
    finally:
        for k, v in previo.items():
            if v is not None:
                os.environ[k] = v


# ----------------------------------------------------------------------
if __name__ == "__main__":
    pruebas = [(n, f) for n, f in globals().items() if n.startswith("test_") and callable(f)]
    pruebas.sort(key=lambda p: p[1].__code__.co_firstlineno)
    fallos = 0
    for nombre, funcion in pruebas:
        try:
            funcion()
            print(f"  OK     {nombre}")
        except Exception:
            fallos += 1
            print(f"  FALLÓ  {nombre}")
            traceback.print_exc(limit=3)
    print(f"\n{len(pruebas) - fallos} de {len(pruebas)} pruebas pasaron")
    sys.exit(1 if fallos else 0)
