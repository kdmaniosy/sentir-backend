"""Hash de contraseñas con la biblioteca estándar (PBKDF2-HMAC-SHA256).

Formato guardado: pbkdf2_sha256$<iteraciones>$<sal en hex>$<hash en hex>
Nunca se guarda la contraseña en claro.
"""
import hashlib
import hmac
import secrets

ITERACIONES = 240_000


def hashear(clave: str) -> str:
    sal = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", clave.encode(), bytes.fromhex(sal), ITERACIONES)
    return f"pbkdf2_sha256${ITERACIONES}${sal}${digest.hex()}"


def verificar(clave: str, almacenado: str) -> bool:
    try:
        algoritmo, iteraciones, sal, esperado = almacenado.split("$")
        if algoritmo != "pbkdf2_sha256":
            return False
        digest = hashlib.pbkdf2_hmac("sha256", clave.encode(), bytes.fromhex(sal), int(iteraciones))
    except (ValueError, AttributeError):
        return False
    return hmac.compare_digest(digest.hex(), esperado)
