"""Levanta las 5 APIs de SENTIR en tu computador con un solo comando.

    python scripts/levantar_local.py                 # modo memoria: sin Supabase, sin internet
    python scripts/levantar_local.py --supabase      # usa el .env de cada API (base de datos real)

Puertos:  usuarios 8001 · centros 8002 · donaciones 8003 · entregas 8004 · inventario 8005
Swagger de cada API:  http://localhost:<puerto>/docs
Para apagar todo: Ctrl+C
    
"""
import os
import subprocess
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
APIS = [("api-usuarios", 8001), ("api-centros", 8002), ("api-donaciones", 8003),
        ("api-entregas", 8004), ("api-inventario", 8005)]


def entorno(con_supabase: bool) -> dict:
    env = dict(os.environ)
    env.update({
        "USUARIOS_API_URL": "http://localhost:8001",
        "CENTROS_API_URL": "http://localhost:8002",
        "DONACIONES_API_URL": "http://localhost:8003",
        "ENTREGAS_API_URL": "http://localhost:8004",
        "INVENTARIO_API_URL": "http://localhost:8005",
    })
    if not con_supabase:
        env.update({
            "DB_MODE": "memory",
            "JWT_SECRET": "secreto-de-prueba-largo-1234567890",
            "SERVICE_API_KEY": "clave-servicio-prueba",
            "SUPERADMIN_NOMBRE": "Super Administrador",
            "SUPERADMIN_CORREO": "super@sentir.org",
            "SUPERADMIN_CLAVE": os.getenv("SUPERADMIN_CLAVE", ""),
        })
    return env


def main() -> None:
    con_supabase = "--supabase" in sys.argv
    env = entorno(con_supabase)
    print("Modo:", "Supabase (usa el .env de cada API)" if con_supabase else "memoria (sin base de datos)")
    procesos = []
    try:
        for carpeta, puerto in APIS:
            procesos.append(subprocess.Popen(
                [sys.executable, "-m", "uvicorn", "main:app", "--port", str(puerto)],
                cwd=RAIZ / carpeta, env=env))
            time.sleep(0.7)
        print("\nAPIs en línea:")
        for carpeta, puerto in APIS:
            print(f"  {carpeta:<16} http://localhost:{puerto}/docs")
        print("\nCtrl+C para apagar todo.\n")
        while all(p.poll() is None for p in procesos):
            time.sleep(1)
        print("Una API se detuvo; revisa el error de arriba. Apagando las demás...")
    except KeyboardInterrupt:
        print("\nApagando...")
    finally:
        for p in procesos:
            if p.poll() is None:
                p.terminate()
        for p in procesos:
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()
