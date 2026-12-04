"""Cliente HTTP genérico para que una API hable con otra.

Toda la comunicación entre servicios pasa por aquí: HTTP/REST con JSON y la
cabecera X-Service-Key. Una API nunca lee las tablas de otra.
"""
import os
from typing import Any, Optional

import httpx
from fastapi import HTTPException, status


class ErrorServicio(Exception):
    """Otro servicio no respondió o respondió con un error inesperado."""


class ClienteServicio:
    def __init__(self, nombre: str, variable_url: str, url_defecto: str):
        self.nombre = nombre
        self.variable_url = variable_url
        self.url_defecto = url_defecto

    @property
    def base(self) -> str:
        return os.getenv(self.variable_url, self.url_defecto).rstrip("/")

    @staticmethod
    def _cabeceras() -> dict:
        cab = {"Accept": "application/json"}
        clave = os.getenv("SERVICE_API_KEY", "")
        if clave:
            cab["X-Service-Key"] = clave
        return cab

    def peticion(self, metodo: str, ruta: str, **kwargs) -> httpx.Response:
        # Render (plan gratis) apaga el servicio tras 15 min sin uso y tarda ~50 s en despertar.
        espera = float(os.getenv("HTTP_TIMEOUT", "60"))
        try:
            with httpx.Client(timeout=espera, headers=self._cabeceras()) as cliente:
                return cliente.request(metodo, f"{self.base}{ruta}", **kwargs)
        except httpx.HTTPError as e:
            raise ErrorServicio(f"No se pudo contactar a {self.nombre}: {e}") from e

    def obtener_json(self, ruta: str, params: Optional[dict] = None) -> Optional[Any]:
        """GET que devuelve el JSON, o None si el recurso no existe (404)."""
        params = {k: v for k, v in (params or {}).items() if v is not None}
        r = self.peticion("GET", ruta, params=params)
        if r.status_code == 404:
            return None
        if r.status_code != 200:
            raise ErrorServicio(f"{self.nombre} respondió {r.status_code}: {r.text[:200]}")
        return r.json()

    def salud(self) -> dict:
        try:
            r = self.peticion("GET", "/")
            return {"url": self.base, "estado": "ok" if r.status_code == 200 else f"http {r.status_code}"}
        except ErrorServicio as e:
            return {"url": self.base, "estado": "caida", "error": str(e)}


def error_503(e: Exception) -> HTTPException:
    return HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, str(e))
