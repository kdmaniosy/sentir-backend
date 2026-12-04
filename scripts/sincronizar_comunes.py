"""Copia los módulos compartidos de `_comun/` a cada API.

Cada API se despliega sola en Render (su carpeta es la raíz del servicio), así que no
puede importar archivos de otra carpeta. Por eso los módulos compartidos viven en `_comun/`
y este script deja una copia idéntica en cada servicio.

Si cambias algo en `_comun/`, vuelve a correr:  python scripts/sincronizar_comunes.py
"""
import shutil
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
COMUN = RAIZ / "_comun"

# Qué módulos necesita cada API
DESTINOS = {
    "api-usuarios":   ["repo.py", "auth.py", "utiles.py"],
    "api-centros":    ["repo.py", "auth.py", "utiles.py", "servicios_http.py"],
    "api-donaciones": ["repo.py", "auth.py", "utiles.py", "servicios_http.py"],
    "api-entregas":   ["repo.py", "auth.py", "utiles.py", "servicios_http.py"],
    "api-inventario": ["repo.py", "auth.py", "utiles.py", "servicios_http.py"],
}

for api, modulos in DESTINOS.items():
    for modulo in modulos:
        shutil.copyfile(COMUN / modulo, RAIZ / api / modulo)
    print(f"{api}: {', '.join(modulos)}")
