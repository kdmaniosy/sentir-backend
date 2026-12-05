
import os

import httpx
import jwt

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Header, Request
from fastapi.responses import Response


# Cargar las variables del archivo .env
load_dotenv()

# Configuración del Gateway
PORT = int(os.getenv("PORT", "8000"))
JWT_SECRET = os.getenv("JWT_SECRET", "")
HTTP_TIMEOUT = float(os.getenv("HTTP_TIMEOUT", "60"))

# Direcciones de los microservicios
SERVICIOS = {
    "usuarios": os.getenv("USUARIOS_URL"),
    "centros": os.getenv("CENTROS_URL"),
    "donaciones": os.getenv("DONACIONES_URL"),
    "entregas": os.getenv("ENTREGAS_URL"),
    "inventario": os.getenv("INVENTARIO_URL"),
}

# Crear la aplicación FastAPI
app = FastAPI(
    title="SENTIR - API Gateway",
    description="Punto de entrada principal para los microservicios de SENTIR.",
    version="1.0.0"
)


def validar_token(authorization: str = Header(default=None)):
    """
    Verifica que el usuario tenga un JWT válido.
    Utiliza el mismo secreto y algoritmo de las cinco APIs.
    """

    # Comprobar que se haya enviado el token
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(
            status_code=401,
            detail="Falta el token de autenticación."
        )

    # Extraer el token de la cabecera
    token = authorization.split(" ", 1)[1]

    try:
        # Decodificar y verificar la firma y expiración
        datos = jwt.decode(
            token,
            JWT_SECRET,
            algorithms=["HS256"]
        )

        # Comprobar que el rol sea válido
        if datos.get("rol") not in ("superadmin", "admin", "donante"):
            raise HTTPException(
                status_code=401,
                detail="Rol de usuario inválido."
            )

        # Comprobar que exista un identificador numérico
        int(datos.get("sub"))

        return datos

    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=401,
            detail="El token expiró. Inicia sesión nuevamente."
        )

    except jwt.InvalidTokenError:
        raise HTTPException(
            status_code=401,
            detail="Token inválido."
        )

    except (TypeError, ValueError):
        raise HTTPException(
            status_code=401,
            detail="El identificador del usuario es inválido."
        )



async def reenviar_solicitud(servicio: str, ruta: str, request: Request):
    """
    Reenvía una solicitud al microservicio correspondiente
    y devuelve su respuesta al cliente.
    """

    # Comprobar que el servicio exista en nuestra configuración
    if servicio not in SERVICIOS or not SERVICIOS[servicio]:
        raise HTTPException(
            status_code=502,
            detail="El microservicio solicitado no está configurado."
        )

    # Construir la dirección del microservicio
    url = f"{SERVICIOS[servicio].rstrip('/')}/{ruta.lstrip('/')}"

    # Conservar los parámetros de la URL
    parametros = request.url.query

    if parametros:
        url = f"{url}?{parametros}"

    # Reenviar únicamente las cabeceras necesarias
    cabeceras = {}

    if "authorization" in request.headers:
        cabeceras["Authorization"] = request.headers["authorization"]

    if "content-type" in request.headers:
        cabeceras["Content-Type"] = request.headers["content-type"]

    # Obtener el contenido de la solicitud
    cuerpo = await request.body()

    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT) as cliente:

            respuesta = await cliente.request(
                method=request.method,
                url=url,
                content=cuerpo,
                headers=cabeceras
            )

        # Devolver al cliente la respuesta del microservicio
        return Response(
            content=respuesta.content,
            status_code=respuesta.status_code,
            headers={
                "Content-Type": respuesta.headers.get(
                    "content-type", "application/json"
                )
            }
        )

    except httpx.TimeoutException:
        raise HTTPException(
            status_code=503,
            detail="El microservicio tardó demasiado en responder."
        )

    except httpx.RequestError:
        raise HTTPException(
            status_code=503,
            detail="No fue posible comunicarse con el microservicio."
        )

from fastapi import Request
import re


@app.get("/")
def inicio():
    return {
        "mensaje": "API Gateway de SENTIR funcionando",
        "estado": "activo"
    }


@app.get("/salud")
def salud():
    return {
        "mensaje": "El API Gateway está funcionando correctamente",
        "estado": "activo"
    }


@app.api_route(
    "/{ruta:path}",
    methods=["GET", "POST", "PUT", "DELETE", "PATCH"]
)
async def gateway(ruta: str, request: Request):

    # Construir la ruta solicitada
    ruta_completa = "/" + ruta.strip("/")

    # 1. Rutas públicas de autenticación
    if ruta_completa in ("/auth/login", "/auth/registro"):
        return await reenviar_solicitud(
            "usuarios", ruta_completa, request
        )

    # 2. Bloquear endpoints exclusivos para comunicación interna
    rutas_internas = (
        "/donaciones/resumen",
        "/donaciones/movimientos",
        "/entregas/resumen",
        "/entregas/movimientos"
    )

    if ruta_completa in rutas_internas:
        raise HTTPException(
            status_code=404,
            detail="Ruta no encontrada."
        )

    # El endpoint /usuarios/{usuario_id} es interno.
    if re.fullmatch(r"/usuarios/\d+", ruta_completa):
        raise HTTPException(
            status_code=404,
            detail="Ruta no encontrada."
        )

    # 3. Las demás rutas requieren un JWT válido
    validar_token(request.headers.get("authorization"))

    # 4. Determinar el microservicio correspondiente

    # Usuarios
    if ruta_completa in ("/usuarios", "/usuarios/me", "/admins"):
        servicio = "usuarios"
        ruta_destino = ruta_completa

    # Centros: distinguir las rutas que pertenecen a inventario
    elif ruta_completa.startswith("/centros/") and re.fullmatch(
        r"/centros/\d+/(inventario|faltantes|minimos|ajustes|resumen|actividad)",
        ruta_completa
    ):
        servicio = "inventario"
        ruta_destino = ruta_completa

    # Centros
    elif ruta_completa == "/centros" or re.fullmatch(
        r"/centros/\d+", ruta_completa
    ):
        servicio = "centros"
        ruta_destino = ruta_completa

    # Recursos
    elif ruta_completa == "/recursos" or ruta_completa.startswith("/recursos/"):
        servicio = "inventario"
        ruta_destino = ruta_completa

    # Donaciones
    elif ruta_completa == "/donaciones" or ruta_completa.startswith("/donaciones/"):
        servicio = "donaciones"
        ruta_destino = ruta_completa

    # Entregas
    elif ruta_completa == "/entregas" or ruta_completa.startswith("/entregas/"):
        servicio = "entregas"
        ruta_destino = ruta_completa

    # Cualquier otra ruta queda rechazada
    else:
        raise HTTPException(
            status_code=404,
            detail="Ruta no encontrada."
        )

    # 5. Enviar la solicitud al microservicio seleccionado
    return await reenviar_solicitud(
        servicio,
        ruta_destino,
        request
    )