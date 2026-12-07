#!/usr/bin/env python3
"""
AQUASALUD NORTE — Capa 2: Meteorología (AEMET OpenData)

Descarga las últimas 24 h de observación horaria de las estaciones configuradas,
calcula la lluvia acumulada ponderada sobre las cuencas que drenan a La Colada y
un índice de riesgo de arrastre. Añade, si la API responde, la previsión horaria
de lluvia de Pozoblanco para las próximas 48 h.

Escribe: meteo.json   (carpeta HIDRICO_SALIDA, por defecto la del script)
Uso normal (cron):      python scraper_aemet.py
Listar estaciones:      python scraper_aemet.py --listar-estaciones
Autor: Proyecto Hídrico — AGS Norte de Córdoba
"""

from __future__ import annotations

import json
import logging
import os
import ssl
import sys
import time
import unicodedata
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent
CONFIG_PATH = Path(os.environ.get("HIDRICO_CONFIG") or (SCRIPT_DIR / "config.json"))
SALIDA_DIR = Path(os.environ.get("HIDRICO_SALIDA", SCRIPT_DIR))

logging.basicConfig(level=logging.INFO, format="%(asctime)s [aemet] %(levelname)s %(message)s",
                    datefmt="%Y-%m-%dT%H:%M:%S")
log = logging.getLogger("aemet")

BASE_URL = "https://opendata.aemet.es/opendata/api"
PAUSA_S = 1.6          # AEMET: máximo 40 peticiones por minuto y usuario
COD_POZOBLANCO = "14054"   # código INE del municipio (figura en aemet.es/.../pozoblanco-id14054)

# Estaciones por defecto. Solo se incluyen códigos comprobados en la web de AEMET
# (página "Hoy y últimos días" de cada estación). El script además comprueba el nombre
# (campo "ubi") de cada respuesta: si no coincide, la estación NO entra en el cálculo.
# Para añadir más: python scraper_aemet.py --listar-estaciones  y copiarlas a config.json
# en "aemet_estaciones". Los pesos son del proyecto (criterio de trabajo, sin calibrar).
ESTACIONES_DEFECTO = []   # Sin estaciones por defecto: Hinojosa del Duque (Zújar) y Villanueva de Córdoba (Yeguas)
#                           quedan fuera porque no representan la lluvia de la cuenca del Guadarramilla ni del
#                           Guadamatilla. La lluvia del panel sale de la estación SIRA EM2-05 (Pozoblanco).
#                           Para usar AEMET, añadir en config.json estaciones de la cuenca vertiente a La Colada.

UMBRAL_ALERTA = 15.0    # mm ponderados acumulados en 24 h (umbral de trabajo, sin calibrar)
UMBRAL_CRITICO = 30.0


class ErrorClave(Exception):
    """La clave AEMET ha sido rechazada (401/403)."""


def _ctx_tls():
    """TLS verificado. Solo con HIDRICO_TLS_INSEGURO=1 se desactiva (último recurso)."""
    if os.environ.get("HIDRICO_TLS_INSEGURO") == "1":
        return ssl._create_unverified_context()
    return ssl.create_default_context()


def _norm(txt: str) -> str:
    t = unicodedata.normalize("NFKD", str(txt or "")).encode("ascii", "ignore").decode()
    return " ".join(t.upper().replace("-", " ").split())


def _decodificar(raw: bytes):
    try:
        return json.loads(raw.decode("utf-8"))
    except UnicodeDecodeError:
        return json.loads(raw.decode("latin-1"))


class AEMETClient:
    def __init__(self, api_key: str):
        self.api_key = api_key
        self.ctx = _ctx_tls()

    def _abrir(self, url: str, cabeceras: dict, timeout: int):
        req = urllib.request.Request(url, headers=cabeceras)
        return urllib.request.urlopen(req, context=self.ctx, timeout=timeout)

    def _get(self, ruta: str, timeout: int = 30):
        """Petición en dos pasos de AEMET: la primera devuelve la dirección de los datos."""
        url = f"{BASE_URL}{ruta}"           # la clave va en cabecera, nunca en la URL (no queda en logs)
        cab = {"api_key": self.api_key, "Accept": "application/json",
               "User-Agent": "AQUASALUD-NORTE/2.1 (AGS Norte de Cordoba)"}
        meta = None
        for intento in (1, 2):
            try:
                with self._abrir(url, cab, timeout) as r:
                    meta = _decodificar(r.read())
                break
            except urllib.error.HTTPError as e:
                if e.code in (401, 403):
                    raise ErrorClave(f"HTTP {e.code}") from e
                if e.code == 429 and intento == 1:
                    log.warning("AEMET limita peticiones (429). Espero 30 s y reintento.")
                    time.sleep(30)
                    continue
                log.warning("AEMET HTTP %s en %s", e.code, ruta)
                return None
            except Exception as e:
                log.warning("AEMET error en %s: %s", ruta, e)
                return None
        if not isinstance(meta, dict):
            return None
        estado = meta.get("estado")
        if estado in (401, 403):
            raise ErrorClave(f"estado {estado}: {meta.get('descripcion')}")
        datos_url = meta.get("datos")
        if not datos_url:
            log.warning("Sin campo 'datos' en %s: %s", ruta, meta.get("descripcion", meta))
            return None
        try:
            with self._abrir(datos_url, {"User-Agent": cab["User-Agent"]}, timeout) as r:
                return _decodificar(r.read())
        except Exception as e:
            log.warning("Error descargando datos de %s: %s", ruta, e)
            return None

    def observacion_24h(self, idema: str):
        d = self._get(f"/observacion/convencional/datos/estacion/{idema}")
        return d if isinstance(d, list) else None

    def prediccion_horaria(self, cod_ine: str):
        return self._get(f"/prediccion/especifica/municipio/horaria/{cod_ine}")

    def inventario(self):
        d = self._get("/valores/climatologicos/inventarioestaciones/todasestaciones")
        return d if isinstance(d, list) else None


def _float(v, default=None):
    if v is None or v == "":
        return default
    if v == "Ip":                      # inapreciable
        return 0.0
    try:
        return float(str(v).replace(",", "."))
    except (ValueError, TypeError):
        return default


def resumen_estacion(est: dict, obs: list | None) -> dict:
    base = {k: v for k, v in est.items() if k != "peso_colada"}
    base.update({"ok": False, "coincide_nombre": None, "ubi": None, "hora_obs": "",
                 "prec_1h_mm": None, "prec_24h_mm": None, "horas_con_dato": 0,
                 "temp_c": None, "racha_kmh": None, "humedad_pct": None})
    if not obs:
        return base
    obs = sorted((o for o in obs if isinstance(o, dict)), key=lambda o: o.get("fint", ""))
    if not obs:
        return base
    ult = obs[-1]
    ubi = ult.get("ubi") or ""
    coincide = _norm(est["nombre"]) in _norm(ubi) or _norm(ubi) in _norm(est["nombre"])
    base["ubi"] = ubi
    base["coincide_nombre"] = bool(coincide)
    if not coincide:
        log.error("La estación %s devuelve '%s' y se esperaba '%s': NO se usa. Revisar códigos.",
                  est["id"], ubi, est["nombre"])
        return base
    precs = [p for p in (_float(o.get("prec")) for o in obs) if p is not None]
    base.update({
        "ok": True, "hora_obs": ult.get("fint", ""),
        "prec_1h_mm": _float(ult.get("prec")),
        "prec_24h_mm": round(sum(precs), 2) if precs else None,
        "horas_con_dato": len(precs),
        "temp_c": _float(ult.get("ta")), "racha_kmh": _float(ult.get("vmax")),
        "humedad_pct": _float(ult.get("hr")),
    })
    return base


def calcular_riesgo_colada(estaciones: list[dict]) -> dict:
    """Lluvia acumulada en 24 h, ponderada por el peso de cuenca de cada estación válida."""
    pond, usadas = 0.0, 0
    for e in estaciones:
        if e["ok"] and e["prec_24h_mm"] is not None:
            pond += e["prec_24h_mm"] * e["peso_colada"]
            usadas += 1
    if usadas == 0:
        return {"lluvia_ponderada_mm": None, "nivel": "sin_datos", "nivel_num": 0,
                "mensaje": "Sin datos meteorológicos válidos. Revisar estaciones (--listar-estaciones).",
                "tiempo_transito_h": None, "estaciones_usadas": 0}
    if pond >= UMBRAL_CRITICO:
        nivel, num, transito = "critico", 3, 24
        msg = (f"Lluvia intensa en 24 h ({pond:.1f} mm pond.). Riesgo alto de arrastre hacia La Colada en 24-48 h.")
    elif pond >= UMBRAL_ALERTA:
        nivel, num, transito = "alerta", 2, 36
        msg = f"Lluvia moderada en 24 h ({pond:.1f} mm pond.). Posible aumento de turbidez en La Colada en 36-48 h."
    elif pond > 0:
        nivel, num, transito = "vigilancia", 1, None
        msg = f"Lluvia leve en 24 h ({pond:.1f} mm pond.). Sin riesgo inmediato."
    else:
        nivel, num, transito = "normal", 0, None
        msg = "Sin precipitación en las últimas 24 h."
    return {"lluvia_ponderada_mm": round(pond, 2), "nivel": nivel, "nivel_num": num, "mensaje": msg,
            "tiempo_transito_h": transito, "estaciones_usadas": usadas,
            "umbral_alerta_mm": UMBRAL_ALERTA, "umbral_critico_mm": UMBRAL_CRITICO,
            "aviso_umbrales": "Umbrales de trabajo del proyecto, sin calibrar."}


def prevision_lluvia_48h(pred) -> dict | None:
    """Suma la lluvia horaria prevista de las próximas 48 h (estructura de la predicción horaria AEMET)."""
    try:
        dias = pred[0]["prediccion"]["dia"]
        ahora = datetime.now().strftime("%Y-%m-%d")
        total, n = 0.0, 0
        for d in dias:
            if str(d.get("fecha", ""))[:10] < ahora:
                continue
            for p in d.get("precipitacion", []):
                v = _float(p.get("value"))
                if v is not None:
                    total += v
                    n += 1
        return {"municipio": COD_POZOBLANCO, "mm_previstos": round(total, 1), "horas_con_dato": n,
                "nota": "Previsión horaria AEMET de Pozoblanco sumada sobre los días devueltos (hasta 48 h)."}
    except Exception as e:
        log.warning("No se pudo interpretar la previsión de Pozoblanco: %s", e)
        return None


def cargar_config() -> dict:
    if not CONFIG_PATH.exists():
        log.error("No existe %s. Copia config.example.json a config.json y rellénalo.", CONFIG_PATH)
        sys.exit(3)
    with open(CONFIG_PATH, encoding="utf-8") as f:
        return json.load(f)


def clave_de(cfg: dict) -> str:
    k = (os.environ.get("AEMET_API_KEY") or cfg.get("aemet_api_key", "")).strip()
    if not k or k.startswith("PON_") or k.startswith("PEDIR"):
        log.error("Falta la clave AEMET (campo aemet_api_key de config.json).")
        sys.exit(3)
    return k


def listar_estaciones(client: AEMETClient):
    inv = client.inventario()
    if not inv:
        print("No se pudo descargar el inventario de estaciones.")
        sys.exit(4)
    print("indicativo | nombre | provincia")
    for e in sorted((x for x in inv if _norm(x.get("provincia")) == "CORDOBA"), key=lambda x: x.get("nombre", "")):
        print(f"{e.get('indicativo')} | {e.get('nombre')} | {e.get('provincia')}")
    print('\nCopia las que quieras a config.json, en "aemet_estaciones", así:')
    print('  {"id": "XXXXX", "nombre": "NOMBRE", "cuenca": "...", "peso_colada": 0.5}')


def main():
    cfg = cargar_config()
    client = AEMETClient(clave_de(cfg))
    try:
        if "--listar-estaciones" in sys.argv:
            return listar_estaciones(client)

        fixture_dir = os.environ.get("HIDRICO_FIXTURE_DIR")
        if fixture_dir and (Path(fixture_dir) / "meteo_fixture.json").exists():
            salida = json.loads((Path(fixture_dir) / "meteo_fixture.json").read_text(encoding="utf-8"))
        else:
            ests = cfg.get("aemet_estaciones") or ESTACIONES_DEFECTO
            resultados = []
            for est in ests:
                log.info("Consultando %s (%s)…", est["id"], est["nombre"])
                resultados.append({**resumen_estacion(est, client.observacion_24h(est["id"])),
                                   "peso_colada": est.get("peso_colada", 0.5)})
                time.sleep(PAUSA_S)
            riesgo = calcular_riesgo_colada(resultados)
            prev = prevision_lluvia_48h(client.prediccion_horaria(COD_POZOBLANCO))
            salida = {
                "generado": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "fuente": "AEMET OpenData — opendata.aemet.es",
                "aviso": "Datos meteorológicos no contrastados. No sustituyen avisos oficiales de AEMET ni Protección Civil.",
                "riesgo_colada": riesgo,
                "prevision_pozoblanco": prev,
                "estaciones": [{k: v for k, v in e.items() if k != "peso_colada"} for e in resultados],
            }
    except ErrorClave as e:
        log.error("AEMET ha rechazado la clave (%s). Pedir otra en opendata.aemet.es/centrodedescargas/altaUsuario "
                  "con el mismo correo y sustituirla en config.json.", e)
        sys.exit(5)

    out = SALIDA_DIR / "meteo.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(salida, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(out)
    r = salida.get("riesgo_colada", {})
    log.info("meteo.json actualizado → %s | riesgo=%s", out, r.get("nivel"))
    if r.get("nivel_num", 0) >= 2:
        log.warning("%s", r.get("mensaje"))   # aviso en el log; no es un error del programa


if __name__ == "__main__":
    main()
