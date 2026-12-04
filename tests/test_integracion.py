"""Pruebas de integración de SENTIR.

Hablan con las cinco APIs ya levantadas (en local o en Render) por HTTP, igual que la app móvil.
No necesitan base de datos limpia: cada ejecución crea sus propios usuarios y centros con
nombres aleatorios.

Cómo correrlas
--------------
1. Levanta las 5 APIs:   python scripts/levantar_local.py      (modo memoria, sin Supabase)
2. En otra terminal:     pip install pytest httpx
                         pytest tests/test_integracion.py -v
   (o simplemente:       python tests/test_integracion.py)

Variables opcionales (para probar en Render): USUARIOS_URL, CENTROS_URL, DONACIONES_URL,
ENTREGAS_URL, INVENTARIO_URL, SERVICE_API_KEY, SUPERADMIN_CORREO, SUPERADMIN_CLAVE.
"""
import os
import random
import string
import sys
import traceback

import httpx

URLS = {
    "usuarios": os.getenv("USUARIOS_URL", "http://localhost:8001").rstrip("/"),
    "centros": os.getenv("CENTROS_URL", "http://localhost:8002").rstrip("/"),
    "donaciones": os.getenv("DONACIONES_URL", "http://localhost:8003").rstrip("/"),
    "entregas": os.getenv("ENTREGAS_URL", "http://localhost:8004").rstrip("/"),
    "inventario": os.getenv("INVENTARIO_URL", "http://localhost:8005").rstrip("/"),
}
CLAVE_SERVICIO = os.getenv("SERVICE_API_KEY", "clave-servicio-prueba")
SUPER_CORREO = os.getenv("SUPERADMIN_CORREO", "super@sentir.org")
SUPER_CLAVE = os.getenv("SUPERADMIN_CLAVE", "")
CLAVE = "Clave-segura-123"
ESPERA = float(os.getenv("HTTP_TIMEOUT", "60"))  # Render tarda ~50 s en despertar


# ----------------------------------------------------------------------
# Ayudas
# ----------------------------------------------------------------------
def pedir(api, metodo, ruta, token=None, json=None, params=None, servicio=False):
    cabeceras = {}
    if token:
        cabeceras["Authorization"] = f"Bearer {token}"
    if servicio:
        cabeceras["X-Service-Key"] = CLAVE_SERVICIO
    return httpx.request(metodo, f"{URLS[api]}{ruta}", json=json, params=params,
                         headers=cabeceras, timeout=ESPERA)


def ok(resp, codigo=200):
    assert resp.status_code == codigo, f"Se esperaba {codigo} y llegó {resp.status_code}: {resp.text}"
    return resp.json()


def aleatorio(n=6):
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=n))


def codigo_centro():
    return "".join(random.choices(string.ascii_uppercase, k=3)) + "-" + "".join(random.choices(string.digits, k=3))


def datos_centro(id_admin, **cambios):
    base = {"codigo": codigo_centro(), "nombre": f"Centro Prueba {aleatorio(4)}", "estado": "activo",
            "direccion": "Calle 12 # 8-45, barrio Santa Clara", "municipio": "Ocaña",
            "departamento": "Norte de Santander", "horario_atencion": "Lunes a viernes · 8:00-17:00",
            "telefono": "+57 315 456 7890", "correo": "ocana@sentir.org",
            "latitud": 8.2373, "longitud": -73.3559, "id_admin": id_admin}
    base.update(cambios)
    return base


def iniciar_sesion(correo, clave):
    return ok(pedir("usuarios", "POST", "/auth/login", json={"correo": correo, "clave": clave}))


def crear_usuario_admin(token_super, nombre):
    correo = f"admin-{aleatorio()}@sentir.org"
    usuario = ok(pedir("usuarios", "POST", "/admins", token=token_super,
                       json={"nombre": nombre, "correo": correo, "clave": CLAVE}), 201)
    return usuario, iniciar_sesion(correo, CLAVE)["access_token"]


_contexto = {}


def ctx():
    """Prepara una sola vez: superadmin, dos admins con su centro, un donante y los recursos."""
    if _contexto:
        return _contexto
    sup = iniciar_sesion(SUPER_CORREO, SUPER_CLAVE)["access_token"]
    admin1, t_admin1 = crear_usuario_admin(sup, "María Fernanda López")
    admin2, t_admin2 = crear_usuario_admin(sup, "Otro Admin")
    centro1 = ok(pedir("centros", "POST", "/centros", token=sup, json=datos_centro(admin1["id"])), 201)
    centro2 = ok(pedir("centros", "POST", "/centros", token=sup,
                       json=datos_centro(admin2["id"], municipio="Cúcuta")), 201)
    correo_donante = f"donante-{aleatorio()}@sentir.org"
    donante = ok(pedir("usuarios", "POST", "/auth/registro",
                       json={"nombre": "Banco de Alimentos", "correo": correo_donante, "clave": CLAVE}), 201)
    t_donante = iniciar_sesion(correo_donante, CLAVE)["access_token"]

    catalogo = ok(pedir("inventario", "GET", "/recursos", token=sup))
    por_nombre = {r["nombre"]: r["id_recurso"] for r in catalogo}
    for nombre, categoria, unidad in [("Arroz", "Alimentos", "kg"), ("Leche", "Alimentos", "L"),
                                      ("Kits de aseo", "Higiene", "kits")]:
        if nombre not in por_nombre:
            nuevo = ok(pedir("inventario", "POST", "/recursos", token=sup,
                             json={"nombre": nombre, "categoria": categoria, "unidad": unidad}), 201)
            por_nombre[nombre] = nuevo["id_recurso"]
    _contexto.update(
        sup=sup, admin1=admin1, t_admin1=t_admin1, admin2=admin2, t_admin2=t_admin2,
        centro1=centro1, centro2=centro2, donante=donante, t_donante=t_donante,
        arroz=por_nombre["Arroz"], leche=por_nombre["Leche"], kits=por_nombre["Kits de aseo"])
    return _contexto


# ----------------------------------------------------------------------
# Salud y autenticación
# ----------------------------------------------------------------------
def test_las_cinco_apis_responden():
    for api in URLS:
        datos = ok(pedir(api, "GET", "/"))
        assert datos["estado"] == "ok", api


def test_registro_login_y_cuenta():
    c = ctx()
    assert c["donante"]["rol"] == "donante"
    assert "clave" not in c["donante"] and "clave_hash" not in c["donante"]
    # correo repetido
    assert pedir("usuarios", "POST", "/auth/registro",
                 json={"nombre": "Otro", "correo": c["donante"]["correo"].upper(), "clave": CLAVE}).status_code == 409
    # login incorrecto
    r = pedir("usuarios", "POST", "/auth/login", json={"correo": c["donante"]["correo"], "clave": "mala-clave-1"})
    assert r.status_code == 401
    mia = ok(pedir("usuarios", "GET", "/usuarios/me", token=c["t_donante"]))
    assert mia["id"] == c["donante"]["id"]


def test_solo_el_superadmin_crea_admins_y_lista_usuarios():
    c = ctx()
    cuerpo = {"nombre": "X Y", "correo": f"x-{aleatorio()}@sentir.org", "clave": CLAVE}
    assert pedir("usuarios", "POST", "/admins", token=c["t_donante"], json=cuerpo).status_code == 403
    assert pedir("usuarios", "POST", "/admins", token=c["t_admin1"], json=cuerpo).status_code == 403
    assert pedir("usuarios", "POST", "/admins", json=cuerpo).status_code == 401
    admins = ok(pedir("usuarios", "GET", "/usuarios", token=c["sup"], params={"rol": "admin"}))
    assert c["admin1"]["id"] in [u["id"] for u in admins]


def test_endpoints_internos_piden_la_clave_de_servicio():
    c = ctx()
    assert pedir("usuarios", "GET", f"/usuarios/{c['donante']['id']}").status_code == 401
    assert pedir("usuarios", "GET", f"/usuarios/{c['donante']['id']}", token=c["t_donante"]).status_code == 403
    interno = ok(pedir("usuarios", "GET", f"/usuarios/{c['donante']['id']}", servicio=True))
    assert set(interno) == {"id", "nombre", "rol"}
    id_centro = c["centro1"]["id_centro"]
    assert pedir("donaciones", "GET", "/donaciones/resumen", params={"centro": id_centro}).status_code == 401
    assert pedir("donaciones", "GET", "/donaciones/resumen", token=c["t_admin1"],
                 params={"centro": id_centro}).status_code == 401
    assert pedir("entregas", "GET", "/entregas/movimientos", params={"centro": id_centro}).status_code == 401
    ok(pedir("entregas", "GET", "/entregas/resumen", params={"centro": id_centro}, servicio=True))


# ----------------------------------------------------------------------
# Centros
# ----------------------------------------------------------------------
def test_crear_centro_validaciones():
    c = ctx()
    centros = "centros"
    # solo el superadmin
    assert pedir(centros, "POST", "/centros", token=c["t_admin1"],
                 json=datos_centro(c["admin1"]["id"])).status_code == 403
    # el admin no existe
    assert pedir(centros, "POST", "/centros", token=c["sup"], json=datos_centro(999999)).status_code == 404
    # el usuario no es admin
    assert pedir(centros, "POST", "/centros", token=c["sup"],
                 json=datos_centro(c["donante"]["id"])).status_code == 409
    # el admin ya tiene un centro
    assert pedir(centros, "POST", "/centros", token=c["sup"],
                 json=datos_centro(c["admin1"]["id"])).status_code == 409
    # código repetido
    otro_admin, _ = crear_usuario_admin(c["sup"], "Admin Sin Centro")
    assert pedir(centros, "POST", "/centros", token=c["sup"],
                 json=datos_centro(otro_admin["id"], codigo=c["centro1"]["codigo"])).status_code == 409
    # coordenadas fuera de rango
    assert pedir(centros, "POST", "/centros", token=c["sup"],
                 json=datos_centro(otro_admin["id"], latitud=123)).status_code == 422


def test_listar_y_consultar_centros():
    c = ctx()
    lista = ok(pedir("centros", "GET", "/centros", token=c["t_donante"],
                     params={"departamento": "norte de santander"}))
    ids = [x["id_centro"] for x in lista]
    assert c["centro1"]["id_centro"] in ids
    assert set(lista[0]) == {"id_centro", "nombre", "latitud", "longitud"}
    assert ok(pedir("centros", "GET", "/centros", token=c["t_donante"], params={"departamento": "Nunca"})) == []
    # un donante no puede buscar por id_admin; el propio admin sí
    assert pedir("centros", "GET", "/centros", token=c["t_donante"],
                 params={"id_admin": c["admin1"]["id"]}).status_code == 403
    propio = ok(pedir("centros", "GET", "/centros", token=c["t_admin1"], params={"id_admin": c["admin1"]["id"]}))
    assert [x["id_centro"] for x in propio] == [c["centro1"]["id_centro"]]
    # perfil con el nombre del admin
    perfil = ok(pedir("centros", "GET", f"/centros/{c['centro1']['id_centro']}", token=c["t_donante"]))
    assert perfil["administrador"] == {"id": c["admin1"]["id"], "nombre": "María Fernanda López"}
    assert pedir("centros", "GET", "/centros/999999", token=c["t_donante"]).status_code == 404


def test_el_admin_solo_edita_algunos_campos_de_su_centro():
    c = ctx()
    ruta = f"/centros/{c['centro1']['id_centro']}"
    nuevo = ok(pedir("centros", "PUT", ruta, token=c["t_admin1"],
                     json={"telefono": "+57 300 000 0000", "horario_atencion": "Lunes a sábado"}))
    assert nuevo["telefono"] == "+57 300 000 0000"
    for prohibido in ({"codigo": "ZZZ-999"}, {"municipio": "Otro"}, {"estado": "inactivo"}, {"id_admin": 1}):
        assert pedir("centros", "PUT", ruta, token=c["t_admin1"], json=prohibido).status_code == 403
    assert pedir("centros", "PUT", ruta, token=c["t_admin2"], json={"nombre": "Robado"}).status_code == 403
    assert pedir("centros", "PUT", ruta, token=c["t_admin1"], json={}).status_code == 400
    assert pedir("centros", "PUT", ruta, token=c["t_admin1"], json={"nombre": None}).status_code == 400
    # el superadmin sí puede cambiar todo
    ok(pedir("centros", "PUT", ruta, token=c["sup"], json={"municipio": "Ocaña"}))


# ----------------------------------------------------------------------
# Donaciones
# ----------------------------------------------------------------------
def test_donar_validaciones():
    c = ctx()
    ok_item = {"id_recurso": c["arroz"], "cantidad": 5}
    base = {"id_centro": c["centro1"]["id_centro"], "items": [ok_item]}
    assert pedir("donaciones", "POST", "/donaciones", json=base).status_code == 401
    assert pedir("donaciones", "POST", "/donaciones", token=c["t_admin1"], json=base).status_code == 403
    d = "donaciones"
    assert pedir(d, "POST", "/donaciones", token=c["t_donante"], json={**base, "items": []}).status_code == 400
    assert pedir(d, "POST", "/donaciones", token=c["t_donante"],
                 json={**base, "items": [{"id_recurso": c["arroz"], "cantidad": 0}]}).status_code == 400
    assert pedir(d, "POST", "/donaciones", token=c["t_donante"],
                 json={**base, "items": [ok_item, ok_item]}).status_code == 400
    assert pedir(d, "POST", "/donaciones", token=c["t_donante"],
                 json={**base, "id_centro": 999999}).status_code == 404
    assert pedir(d, "POST", "/donaciones", token=c["t_donante"],
                 json={**base, "items": [{"id_recurso": 999999, "cantidad": 1}]}).status_code == 404
    assert pedir(d, "POST", "/donaciones", token=c["t_donante"],
                 json={**base, "items": [{"id_recurso": c["arroz"], "cantidad": "mucho"}]}).status_code == 422


def test_no_se_dona_a_un_centro_inactivo():
    c = ctx()
    admin, _ = crear_usuario_admin(c["sup"], "Admin Inactivo")
    centro = ok(pedir("centros", "POST", "/centros", token=c["sup"],
                      json=datos_centro(admin["id"], estado="inactivo")), 201)
    r = pedir("donaciones", "POST", "/donaciones", token=c["t_donante"],
              json={"id_centro": centro["id_centro"], "items": [{"id_recurso": c["arroz"], "cantidad": 1}]})
    assert r.status_code == 409, r.text
    # un donante no ve centros inactivos en el listado
    lista = ok(pedir("centros", "GET", "/centros", token=c["t_donante"]))
    assert centro["id_centro"] not in [x["id_centro"] for x in lista]


# ----------------------------------------------------------------------
# El flujo completo del admin: donar, inventario, faltantes, entregar, ajustar, actividad
# ----------------------------------------------------------------------
def test_flujo_completo_del_centro():
    c = ctx()
    # Centro nuevo para este flujo, así los números son exactos aunque la base no esté limpia
    admin, t_admin = crear_usuario_admin(c["sup"], "María Fernanda López")
    centro = ok(pedir("centros", "POST", "/centros", token=c["sup"],
                      json=datos_centro(admin["id"], nombre="Centro Flujo")), 201)
    id_centro = centro["id_centro"]
    arroz, leche, kits = c["arroz"], c["leche"], c["kits"]

    # --- 1. Un centro sin movimientos tiene el inventario vacío
    vacio = ok(pedir("inventario", "GET", f"/centros/{id_centro}/inventario", token=c["t_donante"]))
    assert vacio["total"] == 0 and vacio["items"] == []

    # --- 2. Donaciones (REC-...)
    d1 = ok(pedir("donaciones", "POST", "/donaciones", token=c["t_donante"],
                  json={"id_centro": id_centro, "observaciones": "Productos en buen estado.",
                        "items": [{"id_recurso": arroz, "cantidad": 40}, {"id_recurso": leche, "cantidad": 12}]}), 201)
    assert d1["codigo"].startswith("REC-") and d1["recibido_por"] == "María Fernanda López"
    ok(pedir("donaciones", "POST", "/donaciones", token=c["t_donante"],
             json={"id_centro": id_centro, "items": [{"id_recurso": arroz, "cantidad": 95},
                                                     {"id_recurso": kits, "cantidad": 36}]}), 201)

    # --- 3. Detalle de la recepción
    det = ok(pedir("donaciones", "GET", f"/donaciones/{d1['id_donacion']}", token=t_admin))
    assert det["donante"] == "Banco de Alimentos" and det["observaciones"] == "Productos en buen estado."
    assert {(i["nombre"], i["unidad"], i["cantidad"]) for i in det["items"]} == {("Arroz", "kg", 40), ("Leche", "L", 12)}
    assert pedir("donaciones", "GET", f"/donaciones/{d1['id_donacion']}", token=c["t_admin2"]).status_code == 403
    assert pedir("donaciones", "GET", "/donaciones/999999", token=t_admin).status_code == 404

    # --- 4. Listas de donaciones: el admin ve las de su centro, el donante las suyas
    lista_admin = ok(pedir("donaciones", "GET", "/donaciones", token=t_admin, params={"size": 1}))
    assert lista_admin["total"] == 2 and len(lista_admin["items"]) == 1
    assert lista_admin["items"][0]["donante"] == "Banco de Alimentos" and "kg Arroz" in lista_admin["items"][0]["resumen"]
    assert pedir("donaciones", "GET", "/donaciones", token=t_admin,
                 params={"centro": c["centro1"]["id_centro"]}).status_code == 403
    mias = ok(pedir("donaciones", "GET", "/donaciones", token=c["t_donante"], params={"centro": id_centro}))
    assert mias["total"] == 2

    # --- 5. Inventario: arroz 135, leche 12, kits 36 (sin mínimos todavía)
    inv = {i["nombre"]: i for i in ok(pedir("inventario", "GET", f"/centros/{id_centro}/inventario",
                                            token=c["t_donante"]))["items"]}
    assert inv["Arroz"]["disponible"] == 135 and inv["Arroz"]["minimo"] is None and inv["Arroz"]["estado"] == "disponible"
    assert inv["Leche"]["disponible"] == 12 and inv["Kits de aseo"]["disponible"] == 36

    # --- 6. El admin define los mínimos (solo el admin de ese centro)
    cuerpo_min = {"items": [{"id_recurso": arroz, "minimo": 50}, {"id_recurso": leche, "minimo": 30},
                            {"id_recurso": kits, "minimo": 10}]}
    ruta_min = f"/centros/{id_centro}/minimos"
    assert pedir("inventario", "PUT", ruta_min, token=c["t_donante"], json=cuerpo_min).status_code == 403
    assert pedir("inventario", "PUT", ruta_min, token=c["t_admin2"], json=cuerpo_min).status_code == 403
    assert pedir("inventario", "PUT", ruta_min, token=t_admin,
                 json={"items": [{"id_recurso": 999999, "minimo": 1}]}).status_code == 404
    ok(pedir("inventario", "PUT", ruta_min, token=t_admin, json=cuerpo_min))

    inv = {i["nombre"]: i for i in ok(pedir("inventario", "GET", f"/centros/{id_centro}/inventario",
                                            token=t_admin, params={"categoria": "alimentos"}))["items"]}
    assert set(inv) == {"Arroz", "Leche"}
    assert inv["Leche"]["estado"] == "bajo_minimo" and inv["Leche"]["faltante"] == 18
    assert inv["Arroz"]["estado"] == "disponible" and inv["Arroz"]["faltante"] == 0

    # --- 7. Faltantes y prioridad
    falt = ok(pedir("inventario", "GET", f"/centros/{id_centro}/faltantes", token=t_admin))
    assert falt["total"] == 1
    assert falt["items"][0]["nombre"] == "Leche" and falt["items"][0]["prioridad"] == "alta"  # 12 de 30 = 40 %

    # --- 8. Entregas (ENT-...)
    entrega = {"tipo_destinatario": "organizacion_comunitaria", "destinatario": "Hogar San José",
               "contacto": "Ana Torres", "telefono": "3156021840",
               "motivo": "Apoyo alimentario y de higiene para 6 familias.",
               "items": [{"id_recurso": arroz, "cantidad": 15}, {"id_recurso": kits, "cantidad": 6}]}
    assert pedir("entregas", "POST", "/entregas", token=c["t_donante"], json=entrega).status_code == 403
    assert pedir("entregas", "POST", "/entregas", token=t_admin, json={**entrega, "items": []}).status_code == 400
    demasiado = {**entrega, "items": [{"id_recurso": leche, "cantidad": 13}]}
    r = pedir("entregas", "POST", "/entregas", token=t_admin, json=demasiado)
    assert r.status_code == 409 and "disponible 12" in r.json()["detail"], r.text
    # el otro admin no tiene arroz en SU centro: los recursos salen del centro de quien entrega
    sin_stock = pedir("entregas", "POST", "/entregas", token=c["t_admin2"],
                      json={**entrega, "items": [{"id_recurso": arroz, "cantidad": 1}]})
    assert sin_stock.status_code == 409, sin_stock.text

    hecha = ok(pedir("entregas", "POST", "/entregas", token=t_admin, json=entrega), 201)
    assert hecha["codigo"].startswith("ENT-") and hecha["estado"] == "completada"
    assert hecha["registrado_por"] == "María Fernanda López"
    cambios = {i["nombre"]: (i["antes"], i["ahora"]) for i in hecha["inventario_actualizado"]}
    assert cambios == {"Arroz": (135, 120), "Kits de aseo": (36, 30)}

    det_e = ok(pedir("entregas", "GET", f"/entregas/{hecha['id_entrega']}", token=t_admin))
    assert det_e["destinatario"] == "Hogar San José" and det_e["registrado_por"] == "María Fernanda López"
    lista_e = ok(pedir("entregas", "GET", "/entregas", token=t_admin))
    assert lista_e["total"] == 1 and "kg Arroz" in lista_e["items"][0]["resumen"]
    assert pedir("entregas", "GET", "/entregas", token=c["t_donante"]).status_code == 403

    # --- 9. Ajustar inventario: el admin cuenta 118 kg y el sistema calcula -2
    ruta_aj = f"/centros/{id_centro}/ajustes"
    ajuste = {"id_recurso": arroz, "tipo": "conteo_fisico", "nueva_existencia": 118, "minimo": 55,
              "motivo": "Diferencia de 2 kg al verificar el peso de los sacos en bodega."}
    assert pedir("inventario", "POST", ruta_aj, token=c["t_admin2"], json=ajuste).status_code == 403
    assert pedir("inventario", "POST", ruta_aj, token=t_admin, json={**ajuste, "motivo": "  "}).status_code == 400
    assert pedir("inventario", "POST", ruta_aj, token=t_admin, json={**ajuste, "nueva_existencia": -1}).status_code == 400
    assert pedir("inventario", "POST", ruta_aj, token=t_admin,
                 json={**ajuste, "id_recurso": 999999}).status_code == 404
    res = ok(pedir("inventario", "POST", ruta_aj, token=t_admin, json=ajuste), 201)
    assert (res["cantidad"], res["disponible_anterior"], res["disponible_nuevo"], res["minimo"]) == (-2, 120, 118, 55)
    # sin cambios no se registra nada
    assert pedir("inventario", "POST", ruta_aj, token=t_admin,
                 json={**ajuste, "nueva_existencia": 118, "minimo": None}).status_code == 400
    inv = {i["nombre"]: i for i in ok(pedir("inventario", "GET", f"/centros/{id_centro}/inventario",
                                            token=t_admin))["items"]}
    assert inv["Arroz"]["disponible"] == 118 and inv["Arroz"]["minimo"] == 55

    # --- 10. Resumen del centro: 3 recursos, 1 bajo el mínimo (leche)
    resumen = ok(pedir("inventario", "GET", f"/centros/{id_centro}/resumen", token=t_admin))
    assert resumen["recursos"] == 3 and resumen["faltantes"] == 1
    assert resumen["recepciones"] == 2 and resumen["entregas"] == 1
    assert resumen["sobre_minimo"] == {"cuantos": 2, "de": 3, "porcentaje": 67}
    assert pedir("inventario", "GET", f"/centros/{id_centro}/resumen", token=c["t_donante"]).status_code == 403
    assert pedir("inventario", "GET", f"/centros/{id_centro}/resumen", token=t_admin,
                 params={"mes": "octubre"}).status_code == 400

    # --- 11. Actividad: 2 recepciones + 1 entrega + 1 ajuste = 4 movimientos
    act = ok(pedir("inventario", "GET", f"/centros/{id_centro}/actividad", token=t_admin))
    assert act["total"] == 4
    assert {m["tipo"] for m in act["items"]} == {"entrada", "salida", "ajuste"}
    assert act["items"][0]["tipo"] == "ajuste"  # lo más reciente primero
    salida = next(m for m in act["items"] if m["tipo"] == "salida")
    assert salida["titulo"] == "Hogar San José" and "-15 kg Arroz" in salida["detalle"]
    entrada = next(m for m in act["items"] if m["tipo"] == "entrada" and "+40 kg Arroz" in m["detalle"])
    assert entrada["titulo"] == "Banco de Alimentos" and "+12 L Leche" in entrada["detalle"]
    assert ok(pedir("inventario", "GET", f"/centros/{id_centro}/actividad", token=t_admin,
                    params={"tipo": "entradas"}))["total"] == 2
    assert ok(pedir("inventario", "GET", f"/centros/{id_centro}/actividad", token=t_admin,
                    params={"tipo": "ajustes", "page": 1, "size": 1}))["total"] == 1
    mes = d1["fecha"][:7]
    assert ok(pedir("inventario", "GET", f"/centros/{id_centro}/actividad", token=t_admin,
                    params={"mes": mes}))["total"] == 4
    assert ok(pedir("inventario", "GET", f"/centros/{id_centro}/actividad", token=t_admin,
                    params={"mes": "2000-01"}))["total"] == 0
    assert pedir("inventario", "GET", f"/centros/{id_centro}/actividad", token=c["t_admin2"]).status_code == 403


def test_inventario_de_un_centro_que_no_existe():
    c = ctx()
    for ruta in ("inventario", "faltantes"):
        assert pedir("inventario", "GET", f"/centros/999999/{ruta}", token=c["t_donante"]).status_code == 404


def test_catalogo_de_recursos():
    c = ctx()
    assert pedir("inventario", "GET", "/recursos").status_code == 401
    lista = ok(pedir("inventario", "GET", "/recursos", token=c["t_donante"], params={"q": "arr"}))
    assert [r["nombre"] for r in lista] == ["Arroz"]
    assert pedir("inventario", "POST", "/recursos", token=c["t_admin1"],
                 json={"nombre": "Cobijas", "categoria": "Abrigo", "unidad": "ud"}).status_code == 403
    assert pedir("inventario", "POST", "/recursos", token=c["sup"],
                 json={"nombre": "arroz", "categoria": "Alimentos", "unidad": "kg"}).status_code == 409
    assert pedir("inventario", "GET", "/recursos/999999", token=c["t_donante"]).status_code == 404


# ----------------------------------------------------------------------
# Para correrlas sin pytest:  python tests/test_integracion.py
# ----------------------------------------------------------------------
if __name__ == "__main__":
    pruebas = [(n, f) for n, f in sorted(globals().items()) if n.startswith("test_") and callable(f)]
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
