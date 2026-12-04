"""Autenticación compartida por las APIs de SENTIR.

Hay dos formas de entrar a una API:
1. Un usuario con un token JWT (cabecera `Authorization: Bearer <token>`).
   El token lo emite la API de Usuarios en POST /auth/login y todas las APIs
   lo verifican con el mismo secreto (JWT_SECRET).
2. Otro servicio, con la cabecera `X-Service-Key` (clave compartida entre APIs).

Roles de usuario: superadmin, admin, donante. Los servicios entre sí actúan con el
rol especial "servicio".
"""
import hmac
import os
import time
from dataclasses import dataclass
from typing import Optional

import jwt
from fastapi import Depends, Header, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

ALGORITMO = "HS256"
ROLES_USUARIO = ("superadmin", "admin", "donante")

_bearer = HTTPBearer(
    auto_error=False,
    description="Token JWT que devuelve POST /auth/login de la API de Usuarios.",
)


@dataclass
class Actor:
    """Quién hace la petición."""
    id: Optional[int]
    rol: str          # superadmin | admin | donante | servicio
    nombre: str = ""

    @property
    def es_servicio(self) -> bool:
        return self.rol == "servicio"


def verificar_configuracion() -> None:
    """Se llama al arrancar: falla pronto si falta un secreto."""
    faltan = [v for v in ("JWT_SECRET", "SERVICE_API_KEY") if not os.getenv(v)]
    if faltan:
        raise RuntimeError(
            f"Faltan variables de entorno: {', '.join(faltan)}. "
            "Deben ser iguales en las cinco APIs."
        )


def _secreto() -> str:
    secreto = os.getenv("JWT_SECRET", "")
    if not secreto:
        raise RuntimeError("Falta JWT_SECRET")
    return secreto


def crear_token(usuario_id: int, rol: str, nombre: str, minutos: int) -> str:
    ahora = int(time.time())
    carga = {"sub": str(usuario_id), "rol": rol, "nombre": nombre,
             "iat": ahora, "exp": ahora + minutos * 60}
    return jwt.encode(carga, _secreto(), algorithm=ALGORITMO)


def _no_autorizado(mensaje: str) -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, mensaje,
                         headers={"WWW-Authenticate": "Bearer"})


def leer_token(token: str) -> Actor:
    try:
        datos = jwt.decode(token, _secreto(), algorithms=[ALGORITMO])
    except jwt.ExpiredSignatureError:
        raise _no_autorizado("El token expiró. Inicia sesión de nuevo.")
    except jwt.InvalidTokenError:
        raise _no_autorizado("Token inválido.")
    rol = datos.get("rol")
    try:
        usuario_id = int(datos.get("sub"))
    except (TypeError, ValueError):
        usuario_id = None
    if rol not in ROLES_USUARIO or usuario_id is None:
        raise _no_autorizado("Token inválido.")
    return Actor(id=usuario_id, rol=rol, nombre=datos.get("nombre", ""))


def clave_servicio_valida(valor: Optional[str]) -> bool:
    esperada = os.getenv("SERVICE_API_KEY", "")
    return bool(esperada and valor and hmac.compare_digest(valor.encode(), esperada.encode()))


def actor_actual(
    credenciales: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
    x_service_key: Optional[str] = Header(None, description="Clave compartida entre servicios"),
) -> Actor:
    if clave_servicio_valida(x_service_key):
        return Actor(id=None, rol="servicio", nombre="servicio")
    if credenciales is None:
        raise _no_autorizado("Falta el token. Envía Authorization: Bearer <token>.")
    return leer_token(credenciales.credentials)


def requiere(*roles: str):
    """Dependencia: solo deja pasar a los roles indicados (puede incluir 'servicio')."""
    def dependencia(actor: Actor = Depends(actor_actual)) -> Actor:
        if actor.rol not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN,
                                f"Esta operación requiere uno de estos roles: {', '.join(roles)}.")
        return actor
    return dependencia


def solo_servicio(
    x_service_key: Optional[str] = Header(None, description="Clave compartida entre servicios"),
) -> None:
    """Dependencia para endpoints internos: exige la clave entre servicios."""
    if not clave_servicio_valida(x_service_key):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED,
                            "Clave de servicio inválida. Este endpoint es solo para otras APIs.")


def es_admin_de(actor: Actor, centro: dict) -> bool:
    """True si el actor es el admin asignado a ese centro."""
    return actor.rol == "admin" and centro.get("id_admin") == actor.id
