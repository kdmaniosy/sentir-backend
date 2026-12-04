"""Acceso a datos genérico de las APIs de SENTIR.

Hay dos implementaciones con la misma interfaz:
- TablaSupabase: la real, usa PostgreSQL en Supabase.
- TablaMemoria: guarda todo en memoria. Sirve para correr y probar las APIs
  sin conexión a internet (DB_MODE=memory).

Cada servicio crea solo las tablas que le pertenecen con `Backend.tabla(...)`.
Ningún servicio toca la tabla de otro.

Los filtros se pasan como diccionario (igualdad) o como lista de tuplas
(campo, operador, valor) con operadores: eq, neq, gt, gte, lt, lte, in.
"""
import os
import threading
from datetime import datetime, timezone
from typing import Any, Optional


class ConflictoUnico(Exception):
    """Se violó un índice único (código 23505 en PostgreSQL)."""


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat()


def _normalizar(filtros) -> list[tuple]:
    if not filtros:
        return []
    if isinstance(filtros, dict):
        return [(campo, "eq", valor) for campo, valor in filtros.items()]
    return list(filtros)


# ----------------------------------------------------------------------
# Supabase
# ----------------------------------------------------------------------
class TablaSupabase:
    def __init__(self, client, nombre: str, pk: str, actualizado_en: bool = True):
        self.client = client
        self.nombre = nombre
        self.pk = pk
        self.sello = actualizado_en

    @staticmethod
    def _ejecutar(consulta):
        from postgrest.exceptions import APIError

        try:
            return consulta.execute()
        except APIError as e:
            if str(getattr(e, "code", "")) == "23505":
                raise ConflictoUnico(str(e)) from e
            raise

    @staticmethod
    def _filtrar(q, filtros):
        for campo, op, valor in _normalizar(filtros):
            if op == "eq":
                q = q.eq(campo, valor)
            elif op == "neq":
                q = q.neq(campo, valor)
            elif op == "gt":
                q = q.gt(campo, valor)
            elif op == "gte":
                q = q.gte(campo, valor)
            elif op == "lt":
                q = q.lt(campo, valor)
            elif op == "lte":
                q = q.lte(campo, valor)
            elif op == "in":
                q = q.in_(campo, list(valor))
            else:
                raise ValueError(f"Operador de filtro desconocido: {op}")
        return q

    def listar(self, filtros=None, orden: Optional[str] = None, desc: bool = False,
               limite: Optional[int] = None) -> list[dict]:
        q = self._filtrar(self.client.table(self.nombre).select("*"), filtros)
        if orden:
            q = q.order(orden, desc=desc)
        if limite:
            q = q.limit(limite)
        return self._ejecutar(q).data

    def obtener(self, id_: int) -> Optional[dict]:
        res = self._ejecutar(
            self.client.table(self.nombre).select("*").eq(self.pk, id_).limit(1))
        return res.data[0] if res.data else None

    def crear(self, datos: dict) -> dict:
        return self._ejecutar(self.client.table(self.nombre).insert(datos)).data[0]

    def crear_muchos(self, lista: list[dict]) -> list[dict]:
        if not lista:
            return []
        return self._ejecutar(self.client.table(self.nombre).insert(lista)).data

    def actualizar(self, id_: int, datos: dict) -> Optional[dict]:
        if self.sello:
            datos = {**datos, "actualizado_en": ahora()}
        res = self._ejecutar(self.client.table(self.nombre).update(datos).eq(self.pk, id_))
        return res.data[0] if res.data else None

    def upsert(self, datos: dict, claves: tuple) -> dict:
        if self.sello:
            datos = {**datos, "actualizado_en": ahora()}
        consulta = self.client.table(self.nombre).upsert(datos, on_conflict=",".join(claves))
        return self._ejecutar(consulta).data[0]

    def eliminar(self, id_: int) -> bool:
        res = self._ejecutar(self.client.table(self.nombre).delete().eq(self.pk, id_))
        return bool(res.data)


# ----------------------------------------------------------------------
# Memoria
# ----------------------------------------------------------------------
class TablaMemoria:
    def __init__(self, nombre: str, pk: str, unicos: tuple = (), actualizado_en: bool = True):
        self.nombre = nombre
        self.pk = pk
        self.unicos = unicos
        self.sello = actualizado_en
        self._datos: dict = {}
        self._siguiente = 1
        self._lock = threading.Lock()

    @staticmethod
    def _cumple(fila: dict, filtros: list) -> bool:
        for campo, op, valor in filtros:
            v = fila.get(campo)
            if op == "eq" and v != valor:
                return False
            if op == "neq" and v == valor:
                return False
            if op == "in" and v not in list(valor):
                return False
            if op in ("gt", "gte", "lt", "lte"):
                if v is None:
                    return False
                if op == "gt" and not v > valor:
                    return False
                if op == "gte" and not v >= valor:
                    return False
                if op == "lt" and not v < valor:
                    return False
                if op == "lte" and not v <= valor:
                    return False
        return True

    def _revisar_unicos(self, fila: dict, excepto: Optional[int] = None) -> None:
        for columnas in self.unicos:
            if any(fila.get(c) is None for c in columnas):
                continue
            for otra in self._datos.values():
                if otra[self.pk] == excepto:
                    continue
                if all(otra.get(c) == fila.get(c) for c in columnas):
                    raise ConflictoUnico(f"Valor repetido en {self.nombre}: {', '.join(columnas)}")

    def listar(self, filtros=None, orden: Optional[str] = None, desc: bool = False,
               limite: Optional[int] = None) -> list[dict]:
        filtros = _normalizar(filtros)
        with self._lock:
            filas = [dict(f) for f in self._datos.values() if self._cumple(f, filtros)]
        clave = orden or self.pk
        filas.sort(key=lambda f: (f.get(clave) is None, f.get(clave)), reverse=desc)
        return filas[:limite] if limite else filas

    def obtener(self, id_: int) -> Optional[dict]:
        with self._lock:
            fila = self._datos.get(id_)
            return dict(fila) if fila else None

    def _insertar(self, datos: dict) -> dict:
        fila = {**datos, self.pk: self._siguiente, "creado_en": ahora()}
        if self.sello:
            fila["actualizado_en"] = ahora()
        self._revisar_unicos(fila)
        self._datos[self._siguiente] = fila
        self._siguiente += 1
        return dict(fila)

    def crear(self, datos: dict) -> dict:
        with self._lock:
            return self._insertar(datos)

    def crear_muchos(self, lista: list) -> list:
        with self._lock:
            return [self._insertar(d) for d in lista]

    def actualizar(self, id_: int, datos: dict) -> Optional[dict]:
        with self._lock:
            fila = self._datos.get(id_)
            if not fila:
                return None
            nueva = {**fila, **datos}
            if self.sello:
                nueva["actualizado_en"] = ahora()
            self._revisar_unicos(nueva, excepto=id_)
            self._datos[id_] = nueva
            return dict(nueva)

    def upsert(self, datos: dict, claves: tuple) -> dict:
        with self._lock:
            for fila in self._datos.values():
                if all(fila.get(c) == datos.get(c) for c in claves):
                    fila.update(datos)
                    if self.sello:
                        fila["actualizado_en"] = ahora()
                    return dict(fila)
            return self._insertar(datos)

    def eliminar(self, id_: int) -> bool:
        with self._lock:
            return self._datos.pop(id_, None) is not None


# ----------------------------------------------------------------------
# Fábrica
# ----------------------------------------------------------------------
class Backend:
    """Elige Supabase o memoria según las variables de entorno."""

    def __init__(self):
        self.memoria = os.getenv("DB_MODE", "").lower() == "memory"
        self.client: Any = None
        if not self.memoria:
            url, key = os.getenv("SUPABASE_URL"), os.getenv("SUPABASE_KEY")
            if not url or not key:
                raise RuntimeError(
                    "Faltan SUPABASE_URL y SUPABASE_KEY. Configúralas en .env "
                    "o usa DB_MODE=memory para pruebas locales."
                )
            from supabase import create_client

            self.client = create_client(url, key)

    def tabla(self, nombre: str, pk: str, unicos: tuple = (), actualizado_en: bool = True):
        if self.memoria:
            return TablaMemoria(nombre, pk, unicos, actualizado_en)
        return TablaSupabase(self.client, nombre, pk, actualizado_en)


def crear_backend() -> Backend:
    return Backend()
