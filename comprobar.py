#!/usr/bin/env python3
"""
AQUASALUD NORTE — Comprobación de la instalación (la ejecuta el informático UNA VEZ, con las claves reales).

    /opt/aquasalud-norte/venv/bin/python /opt/aquasalud-norte/comprobar.py

Comprueba: versión de Python, config.json, salida a Internet a cada dominio, clave Copernicus (token),
catálogo Sentinel-2, clave AEMET, estaciones AEMET configuradas y frescura de los datos publicados.
No escribe nada ni imprime ninguna clave. Termina con código 0 si todo está bien y 1 si hay fallos.
"""
from __future__ import annotations

import json
import os
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

AQUI = Path(__file__).resolve().parent
CONFIG = Path(os.environ.get("HIDRICO_CONFIG") or (AQUI / "config.json"))
WEB_DATA = Path(os.environ.get("HIDRICO_SALIDA", "")) if os.environ.get("HIDRICO_SALIDA") else None

TOKEN_URL = "https://identity.dataspace.copernicus.eu/auth/realms/CDSE/protocol/openid-connect/token"
STAC_URL = "https://catalogue.dataspace.copernicus.eu/stac/search"
AEMET = "https://opendata.aemet.es/opendata/api"

DOMINIOS = [
    ("www.chguadalquivir.es", "Embalses y ríos (SAIH)"),
    ("www.embalses.net", "Respaldo La Colada"),
    ("sinac.sanidad.gob.es", "Calidad del agua de consumo"),
    ("opendata.aemet.es", "Meteorología"),
    ("www.siraguadiana.com", "Calidad fisicoquímica (SIRA)"),
    ("identity.dataspace.copernicus.eu", "Copernicus: acceso"),
    ("catalogue.dataspace.copernicus.eu", "Copernicus: catálogo"),
    ("sh.dataspace.copernicus.eu", "Copernicus: imágenes e índices"),
]

fallos = 0


def ctx():
    if os.environ.get("HIDRICO_TLS_INSEGURO") == "1":
        return ssl._create_unverified_context()
    return ssl.create_default_context()


def marca(ok: bool, texto: str, detalle: str = ""):
    global fallos
    if not ok:
        fallos += 1
    print(f"  [{'OK' if ok else 'FALLO'}] {texto}" + (f"  → {detalle}" if detalle else ""))


def limpiar(txt: str, secretos: list[str]) -> str:
    for s in secretos:
        if s:
            txt = txt.replace(s, "***")
    return txt[:200]


def peticion(url, datos=None, cab=None, metodo=None, timeout=30):
    req = urllib.request.Request(url, data=datos, headers=cab or {}, method=metodo)
    return urllib.request.urlopen(req, context=ctx(), timeout=timeout)


def paso_python():
    print("1. Python y entorno")
    marca(sys.version_info >= (3, 9), f"Python {sys.version_info.major}.{sys.version_info.minor} (mínimo 3.9)")
    for m in ("requests", "bs4", "lxml"):
        try:
            __import__(m)
            marca(True, f"módulo {m}")
        except ImportError:
            marca(False, f"módulo {m}", "ejecutar con el python del venv (…/venv/bin/python)")


def paso_config():
    print("2. config.json")
    if not CONFIG.exists():
        marca(False, f"existe {CONFIG}", "copiar config.example.json a config.json")
        return {}
    cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    marca(True, f"existe {CONFIG}")
    modo = oct(CONFIG.stat().st_mode & 0o777)
    permisos_ok = (CONFIG.stat().st_mode & 0o077) == 0
    marca(permisos_ok, f"permisos {modo}", "" if permisos_ok else "debe ser 600: chmod 600 config.json")
    for k in ("aemet_api_key", "sentinel2_client_id", "sentinel2_client_secret"):
        v = str(cfg.get(k, "")).strip()
        marca(bool(v) and not v.startswith(("PEDIR", "PON_")), f"{k} rellenado")
    return cfg


def paso_red():
    print("3. Salida a Internet (HTTPS 443)")
    for host, para in DOMINIOS:
        try:
            with peticion(f"https://{host}/", timeout=20) as r:
                marca(True, f"{host}", f"{para}; HTTP {r.status}")
        except urllib.error.HTTPError as e:
            marca(True, f"{host}", f"{para}; responde HTTP {e.code} (alcanzable)")
        except Exception as e:
            marca(False, f"{host}", f"{para}; {limpiar(str(e), [])}")


def paso_copernicus(cfg):
    print("4. Copernicus Data Space (Sentinel-2)")
    cid, sec = str(cfg.get("sentinel2_client_id", "")).strip(), str(cfg.get("sentinel2_client_secret", "")).strip()
    if not cid or not sec:
        marca(False, "credenciales", "faltan en config.json")
        return
    datos = urllib.parse.urlencode({"grant_type": "client_credentials", "client_id": cid, "client_secret": sec}).encode()
    try:
        with peticion(TOKEN_URL, datos, {"Content-Type": "application/x-www-form-urlencoded"}, "POST") as r:
            resp = json.loads(r.read().decode("utf-8"))
        tok = resp.get("access_token")
        marca(bool(tok), "token OAuth obtenido", f"caduca en {resp.get('expires_in', '?')} s")
    except urllib.error.HTTPError as e:
        marca(False, "token OAuth", f"HTTP {e.code}: Client ID o Secret incorrectos, o cliente borrado")
        return
    except Exception as e:
        marca(False, "token OAuth", limpiar(str(e), [cid, sec]))
        return
    if not tok:
        return
    ahora = datetime.now(timezone.utc)
    cuerpo = json.dumps({"collections": ["sentinel-2-l2a"], "bbox": cfg.get("sentinel2_bbox_la_colada", [-5.04, 38.47, -4.96, 38.56]),
                         "datetime": f"{(ahora - timedelta(days=30)).strftime('%Y-%m-%dT%H:%M:%SZ')}/{ahora.strftime('%Y-%m-%dT%H:%M:%SZ')}",
                         "limit": 1}).encode()
    try:
        with peticion(STAC_URL, cuerpo, {"Authorization": f"Bearer {tok}", "Content-Type": "application/json"}, "POST") as r:
            n = len(json.loads(r.read().decode("utf-8")).get("features", []))
        marca(True, "catálogo de imágenes responde", f"{n} imagen(es) en los últimos 30 días sobre La Colada")
    except Exception as e:
        marca(False, "catálogo de imágenes", limpiar(str(e), [cid, sec, tok]))


def aemet_get(ruta, clave):
    with peticion(f"{AEMET}{ruta}", cab={"api_key": clave, "Accept": "application/json"}) as r:
        meta = json.loads(r.read().decode("utf-8"))
    if meta.get("estado") not in (None, 200) or not meta.get("datos"):
        raise RuntimeError(f"estado {meta.get('estado')}: {meta.get('descripcion')}")
    time.sleep(1.6)
    with peticion(meta["datos"]) as r:
        raw = r.read()
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return json.loads(raw.decode("latin-1"))


def paso_aemet(cfg):
    print("5. AEMET OpenData")
    clave = str(cfg.get("aemet_api_key", "")).strip()
    if not clave or clave.startswith(("PEDIR", "PON_")):
        marca(False, "clave AEMET", "falta en config.json")
        return
    try:
        inv = aemet_get("/valores/climatologicos/inventarioestaciones/todasestaciones", clave)
        marca(isinstance(inv, list) and len(inv) > 0, "clave aceptada; inventario de estaciones", f"{len(inv)} estaciones")
    except urllib.error.HTTPError as e:
        marca(False, "clave AEMET", f"HTTP {e.code}: clave rechazada; pedir otra con el mismo correo")
        return
    except Exception as e:
        marca(False, "clave AEMET", limpiar(str(e), [clave]))
        return
    sys.path.insert(0, str(AQUI))
    try:
        import scraper_aemet as a
        ests = cfg.get("aemet_estaciones") or a.ESTACIONES_DEFECTO
    except Exception as e:
        marca(False, "cargar scraper_aemet.py", str(e))
        return
    for est in ests:
        time.sleep(1.6)
        try:
            obs = aemet_get(f"/observacion/convencional/datos/estacion/{est['id']}", clave)
            r = a.resumen_estacion(est, obs)
            marca(bool(r["ok"]), f"estación {est['id']} {est['nombre']}",
                  f"{r['horas_con_dato']} h con dato; AEMET la llama '{r['ubi']}'")
        except Exception as e:
            marca(False, f"estación {est['id']} {est['nombre']}", limpiar(str(e), [clave]))


def paso_datos():
    print("6. Datos publicados (solo si se pasó HIDRICO_SALIDA)")
    if not WEB_DATA or not WEB_DATA.exists():
        print("  (omitido) Para activarlo: HIDRICO_SALIDA=/var/www/html/aquasalud/data … comprobar.py")
        return
    limites = {"sira.json": 3, "embalses.json": 3, "meteo.json": 3, "sinac_calidad.json": 24 * 2, "sentinel2.json": 24 * 8}
    for nombre, horas in limites.items():
        f = WEB_DATA / nombre
        if not f.exists():
            marca(False, nombre, "no existe todavía (esperar a la siguiente pasada del cron)")
            continue
        edad = (time.time() - f.stat().st_mtime) / 3600
        marca(edad <= horas, nombre, f"actualizado hace {edad:.1f} h (límite {horas} h)")


if __name__ == "__main__":
    print("AQUASALUD NORTE — comprobación de la instalación\n")
    paso_python()
    cfg = paso_config()
    paso_red()
    paso_copernicus(cfg)
    paso_aemet(cfg)
    paso_datos()
    print("\n" + ("TODO CORRECTO." if fallos == 0 else f"HAY {fallos} FALLO(S). Revisar las líneas marcadas FALLO."))
    sys.exit(0 if fallos == 0 else 1)
