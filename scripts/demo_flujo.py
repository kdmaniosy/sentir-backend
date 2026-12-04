"""Demo narrada del backend de SENTIR: recorre el flujo completo de un centro de acopio.

Úsala para exponer o para ver cómo se conectan las cinco APIs:

    python scripts/levantar_local.py          (en otra terminal)
    python scripts/demo_flujo.py

Cada paso imprime la petición y la respuesta. Para usarla en Render, define las variables
USUARIOS_URL, CENTROS_URL, DONACIONES_URL, ENTREGAS_URL, INVENTARIO_URL, SUPERADMIN_CORREO y SUPERADMIN_CLAVE.
"""
import json
import os
import random
import string

import httpx

URLS = {
    "usuarios": os.getenv("USUARIOS_URL", "http://localhost:8001").rstrip("/"),
    "centros": os.getenv("CENTROS_URL", "http://localhost:8002").rstrip("/"),
    "donaciones": os.getenv("DONACIONES_URL", "http://localhost:8003").rstrip("/"),
    "entregas": os.getenv("ENTREGAS_URL", "http://localhost:8004").rstrip("/"),
    "inventario": os.getenv("INVENTARIO_URL", "http://localhost:8005").rstrip("/"),
}
SUPER_CORREO = os.getenv("SUPERADMIN_CORREO", "super@sentir.org")
SUPER_CLAVE = os.getenv("SUPERADMIN_CLAVE", "")
SUFIJO = "".join(random.choices(string.ascii_lowercase + string.digits, k=5))
paso = 0


def llamar(titulo, api, metodo, ruta, token=None, json_=None, params=None, esperado=200):
    global paso
    paso += 1
    print(f"\n{'=' * 78}\nPaso {paso}: {titulo}\n{'=' * 78}")
    print(f"{metodo} {URLS[api]}{ruta}" + (f"  {params}" if params else ""))
    if json_ is not None:
        print("Cuerpo:", json.dumps(json_, ensure_ascii=False))
    cab = {"Authorization": f"Bearer {token}"} if token else {}
    r = httpx.request(metodo, f"{URLS[api]}{ruta}", json=json_, params=params, headers=cab, timeout=90)
    print(f"-> {r.status_code}")
    try:
        print(json.dumps(r.json(), indent=2, ensure_ascii=False))
    except ValueError:
        print(r.text)
    if r.status_code != esperado:
        raise SystemExit(f"Se esperaba {esperado}. Detengo la demo.")
    return r.json()


def main():
    print("DEMO · SENTIR: flujo completo de un centro de acopio")

    sup = llamar("El superadmin inicia sesión", "usuarios", "POST", "/auth/login",
                 json_={"correo": SUPER_CORREO, "clave": SUPER_CLAVE})["access_token"]

    admin = llamar("El superadmin crea al administrador del centro", "usuarios", "POST", "/admins", token=sup,
                   json_={"nombre": "María Fernanda López", "correo": f"maria-{SUFIJO}@sentir.org",
                          "clave": "Clave-segura-123"}, esperado=201)
    t_admin = llamar("La admin inicia sesión", "usuarios", "POST", "/auth/login",
                     json_={"correo": f"maria-{SUFIJO}@sentir.org", "clave": "Clave-segura-123"})["access_token"]

    centro = llamar("El superadmin crea el centro y lo asigna a la admin "
                    "(Centros le pregunta a Usuarios si es admin)", "centros", "POST", "/centros", token=sup,
                    json_={"codigo": "OC-" + "".join(random.choices(string.digits, k=3)),
                           "nombre": "Centro Ocaña", "direccion": "Calle 12 # 8-45, barrio Santa Clara",
                           "municipio": "Ocaña", "departamento": "Norte de Santander",
                           "horario_atencion": "Lunes a viernes · 8:00-17:00", "telefono": "+57 315 456 7890",
                           "correo": "ocana@sentir.org", "latitud": 8.2373, "longitud": -73.3559,
                           "id_admin": admin["id"]}, esperado=201)
    id_centro = centro["id_centro"]

    llamar("Un donante se registra", "usuarios", "POST", "/auth/registro",
           json_={"nombre": "Banco de Alimentos", "correo": f"banco-{SUFIJO}@sentir.org",
                  "clave": "Clave-segura-123"}, esperado=201)
    t_donante = llamar("El donante inicia sesión", "usuarios", "POST", "/auth/login",
                       json_={"correo": f"banco-{SUFIJO}@sentir.org", "clave": "Clave-segura-123"})["access_token"]

    llamar("El donante busca centros en su departamento (funcionalidad 3)", "centros", "GET", "/centros",
           token=t_donante, params={"departamento": "Norte de Santander"})

    recursos = {r["nombre"]: r["id_recurso"] for r in llamar(
        "El donante consulta el catálogo para armar el formulario", "inventario", "GET", "/recursos", token=t_donante)}
    arroz, leche, kits = recursos["Arroz"], recursos["Leche"], recursos["Kits de aseo"]

    llamar("El donante dona 40 kg de arroz y 12 L de leche (funcionalidad 1: Donaciones consulta a Centros "
           "e Inventario)", "donaciones", "POST", "/donaciones", token=t_donante, esperado=201,
           json_={"id_centro": id_centro, "observaciones": "Productos en buen estado.",
                  "items": [{"id_recurso": arroz, "cantidad": 40}, {"id_recurso": leche, "cantidad": 12}]})
    llamar("Otra donación: 95 kg de arroz y 36 kits de aseo", "donaciones", "POST", "/donaciones",
           token=t_donante, esperado=201,
           json_={"id_centro": id_centro, "items": [{"id_recurso": arroz, "cantidad": 95},
                                                    {"id_recurso": kits, "cantidad": 36}]})

    llamar("La admin define los mínimos de su centro", "inventario", "PUT", f"/centros/{id_centro}/minimos",
           token=t_admin, json_={"items": [{"id_recurso": arroz, "minimo": 50},
                                           {"id_recurso": leche, "minimo": 30},
                                           {"id_recurso": kits, "minimo": 10}]})

    llamar("Inventario del centro (funcionalidad 2): donaciones − entregas + ajustes",
           "inventario", "GET", f"/centros/{id_centro}/inventario", token=t_admin)
    llamar("Recursos faltantes: la leche está en 40 % de su mínimo → prioridad alta",
           "inventario", "GET", f"/centros/{id_centro}/faltantes", token=t_admin)

    llamar("La admin entrega 15 kg de arroz y 6 kits (Entregas valida el disponible en Inventario)",
           "entregas", "POST", "/entregas", token=t_admin, esperado=201,
           json_={"tipo_destinatario": "organizacion_comunitaria", "destinatario": "Hogar San José",
                  "contacto": "Ana Torres", "telefono": "3156021840",
                  "motivo": "Apoyo alimentario y de higiene para 6 familias vinculadas al hogar.",
                  "items": [{"id_recurso": arroz, "cantidad": 15}, {"id_recurso": kits, "cantidad": 6}]})
    llamar("Si intenta entregar más de lo que hay, la API lo rechaza", "entregas", "POST", "/entregas",
           token=t_admin, esperado=409,
           json_={"tipo_destinatario": "familia", "destinatario": "Familia Pérez", "motivo": "Apoyo alimentario",
                  "items": [{"id_recurso": leche, "cantidad": 50}]})

    llamar("Ajustar inventario: contó 118 kg de arroz y el sistema decía 120", "inventario", "POST",
           f"/centros/{id_centro}/ajustes", token=t_admin, esperado=201,
           json_={"id_recurso": arroz, "tipo": "conteo_fisico", "nueva_existencia": 118,
                  "motivo": "Diferencia de 2 kg al verificar el peso de los sacos en bodega."})

    llamar("Resumen del centro (pantalla Inicio)", "inventario", "GET", f"/centros/{id_centro}/resumen", token=t_admin)
    llamar("Historial de actividad: entradas, salidas y ajustes", "inventario", "GET",
           f"/centros/{id_centro}/actividad", token=t_admin)
    print("\nDemo terminada: las 5 APIs trabajaron juntas.")


if __name__ == "__main__":
    main()
