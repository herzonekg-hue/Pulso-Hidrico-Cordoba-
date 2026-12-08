#!/usr/bin/env python3
"""
Pruebas SIN red de los componentes nuevos o corregidos (AEMET, Sentinel-2, comprobar.py y comprobaciones estáticas).
Las respuestas de AEMET y Copernicus se simulan; sirven para comprobar la lógica y el manejo de errores.
No sustituyen a  comprobar.py , que es la prueba real con las claves en el servidor.

    python pruebas/test_offline.py
"""
import ast
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))


class Resp:
    def __init__(self, cuerpo, status=200):
        self.cuerpo = cuerpo if isinstance(cuerpo, bytes) else json.dumps(cuerpo).encode("utf-8")
        self.status = status

    def read(self):
        return self.cuerpo

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def obs_horas(ubi, prec_por_hora, idema="X"):
    return [{"idema": idema, "ubi": ubi, "fint": f"2026-12-04T{h:02d}:00:00", "prec": p, "ta": 9.5, "vmax": 20.1, "hr": 80.0}
            for h, p in enumerate(prec_por_hora)]


class Router:
    """Simula opendata.aemet.es (dos pasos) y Copernicus."""
    def __init__(self, obs, clave_ok=True, latin1=False):
        self.obs, self.clave_ok, self.latin1 = obs, clave_ok, latin1
        self.peticiones = []

    def __call__(self, req, context=None, timeout=None):
        url = req.full_url if hasattr(req, "full_url") else req
        cab = {k.lower(): v for k, v in (req.header_items() if hasattr(req, "header_items") else [])}
        self.peticiones.append((url, cab, getattr(req, "data", None)))
        if context is None:
            raise AssertionError("urlopen sin contexto TLS")
        if "opendata.aemet.es/opendata/api/" in url:
            if not self.clave_ok or cab.get("api_key") != "CLAVE-AEMET-DE-PRUEBA":
                raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b""))
            ruta = url.split("/opendata/api")[1]
            return Resp({"descripcion": "exito", "estado": 200, "datos": "https://opendata.aemet.es/opendata/sh/" + ruta.strip("/").replace("/", "_")})
        if "opendata.aemet.es/opendata/sh/" in url:
            assert "api_key" not in cab, "la clave no debe enviarse al segundo paso"
            clave = url.rsplit("/", 1)[1]
            if "observacion" in clave:
                idema = clave.rsplit("_", 1)[1]
                datos = self.obs[idema]
                cuerpo = json.dumps(datos, ensure_ascii=False).encode("latin-1" if self.latin1 else "utf-8")
                return Resp(cuerpo)
            if "prediccion" in clave:
                return Resp([{"nombre": "Pozoblanco", "prediccion": {"dia": [
                    {"fecha": "2099-01-01T00:00:00", "precipitacion": [{"value": "1.5", "periodo": "00"}, {"value": "0", "periodo": "01"}]},
                    {"fecha": "2099-01-02T00:00:00", "precipitacion": [{"value": "2.0", "periodo": "00"}]}]}}])
            if "inventarioestaciones" in clave:
                return Resp([{"indicativo": "4267X", "nombre": "HINOJOSA DEL DUQUE", "provincia": "CORDOBA"},
                             {"indicativo": "9999", "nombre": "OTRA", "provincia": "MADRID"}])
        if "identity.dataspace.copernicus.eu" in url:
            datos = (req.data or b"").decode()
            if "client_secret=SECRETO-S2" not in datos:
                raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b'{"error":"unauthorized_client"}'))
            return Resp({"access_token": "TOK", "expires_in": 600})
        if "catalogue.dataspace.copernicus.eu/stac/search" in url:
            return Resp({"features": [{"id": "S2B_TEST", "properties": {"datetime": "2026-12-02T11:00:00Z", "eo:cloud_cover": 2.5}}]})
        if url.endswith("/api/v1/statistics"):
            b = lambda m: {"bands": {"B0": {"stats": {"mean": m}}}}
            return Resp({"data": [{"outputs": {"ndwi": b(0.45), "ndti": b(0.02), "chl": b(0.1)}}]})
        if url.endswith("/api/v1/process"):
            return Resp(b"\xff\xd8\xff\xe0JFIF-TEST-JPEG")
        raise AssertionError("URL no simulada: " + url)


def config_temporal(extra=None):
    d = tempfile.mkdtemp()
    cfg = {"aemet_api_key": "CLAVE-AEMET-DE-PRUEBA", "sentinel2_client_id": "ID-S2", "sentinel2_client_secret": "SECRETO-S2"}
    cfg.update(extra or {})
    p = Path(d) / "config.json"
    p.write_text(json.dumps(cfg), encoding="utf-8")
    p.chmod(0o600)
    return d, p


def cargar(nombre, cfg_path, salida):
    os.environ["HIDRICO_CONFIG"] = str(cfg_path)
    os.environ["HIDRICO_SALIDA"] = str(salida)
    os.environ.pop("HIDRICO_FIXTURE_DIR", None)
    sys.modules.pop(nombre, None)
    return __import__(nombre)


class TestAemet(unittest.TestCase):
    # Estaciones solo de prueba: el programa ya no trae estaciones por defecto.
    EST_PRUEBA = {"aemet_estaciones": [
        {"id": "4267X", "nombre": "HINOJOSA DEL DUQUE", "peso_colada": 0.4},
        {"id": "5390Y", "nombre": "VILLANUEVA DE CÓRDOBA", "peso_colada": 0.6}]}

    def ejecutar(self, router, extra=None, argv=None):
        d, cfg = config_temporal({**self.EST_PRUEBA, **(extra or {})})
        a = cargar("scraper_aemet", cfg, d)
        a.PAUSA_S = 0
        with mock.patch("urllib.request.urlopen", router), mock.patch.object(sys, "argv", argv or ["x"]):
            try:
                a.main()
                codigo = 0
            except SystemExit as e:
                codigo = e.code
        sal = Path(d) / "meteo.json"
        return codigo, (json.loads(sal.read_text(encoding="utf-8")) if sal.exists() else None)

    def test_flujo_completo_y_riesgo(self):
        r = Router({"4267X": obs_horas("HINOJOSA DEL DUQUE", ["10,0"] + ["0.0"] * 22 + ["Ip"], "4267X"),
                    "5390Y": obs_horas("VILLANUEVA DE CÓRDOBA", ["20.0"] + ["0.0"] * 23, "5390Y")})
        codigo, s = self.ejecutar(r)
        self.assertEqual(codigo, 0)
        e = {x["id"]: x for x in s["estaciones"]}
        self.assertTrue(e["4267X"]["ok"] and e["5390Y"]["ok"])
        self.assertEqual(e["4267X"]["prec_24h_mm"], 10.0)          # coma decimal e "Ip" tratados
        self.assertEqual(s["riesgo_colada"]["lluvia_ponderada_mm"], 16.0)   # 10*0.4 + 20*0.6
        self.assertEqual(s["riesgo_colada"]["nivel"], "alerta")
        self.assertEqual(s["prevision_pozoblanco"]["mm_previstos"], 3.5)
        # la clave solo va en cabecera y nunca en la URL
        for url, cab, _ in r.peticiones:
            self.assertNotIn("CLAVE-AEMET", url)
        self.assertTrue(any(c.get("api_key") == "CLAVE-AEMET-DE-PRUEBA" for _, c, _ in r.peticiones))

    def test_estacion_con_nombre_distinto_no_cuenta(self):
        r = Router({"4267X": obs_horas("CORDOBA AEROPUERTO", ["30.0"] * 24, "4267X"),
                    "5390Y": obs_horas("VILLANUEVA DE CORDOBA", ["0.0"] * 24, "5390Y")})
        _, s = self.ejecutar(r)
        e = {x["id"]: x for x in s["estaciones"]}
        self.assertFalse(e["4267X"]["ok"])
        self.assertEqual(s["riesgo_colada"]["estaciones_usadas"], 1)
        self.assertEqual(s["riesgo_colada"]["nivel"], "normal")

    def test_sin_estaciones_validas(self):
        r = Router({"4267X": [], "5390Y": []})
        _, s = self.ejecutar(r)
        self.assertEqual(s["riesgo_colada"]["nivel"], "sin_datos")

    def test_clave_rechazada(self):
        codigo, s = self.ejecutar(Router({}, clave_ok=False))
        self.assertEqual(codigo, 5)
        self.assertIsNone(s)

    def test_datos_en_latin1(self):
        r = Router({"4267X": obs_horas("HINOJOSA DEL DUQUE", ["1.0"] * 24, "4267X"),
                    "5390Y": obs_horas("VILLANUEVA DE CÓRDOBA", ["0.0"] * 24, "5390Y")}, latin1=True)
        _, s = self.ejecutar(r)
        self.assertTrue({x["id"]: x for x in s["estaciones"]}["5390Y"]["ok"])

    def test_estaciones_desde_config(self):
        r = Router({"4267X": obs_horas("HINOJOSA DEL DUQUE", ["1.0"] * 24, "4267X")})
        _, s = self.ejecutar(r, extra={"aemet_estaciones": [{"id": "4267X", "nombre": "Hinojosa del Duque", "peso_colada": 1.0}]})
        self.assertEqual(len(s["estaciones"]), 1)
        self.assertEqual(s["riesgo_colada"]["lluvia_ponderada_mm"], 24.0)

    def test_listar_estaciones(self):
        d, cfg = config_temporal()
        a = cargar("scraper_aemet", cfg, d)
        with mock.patch("urllib.request.urlopen", Router({})), mock.patch.object(sys, "argv", ["x", "--listar-estaciones"]):
            with mock.patch("sys.stdout", new_callable=io.StringIO) as out:
                a.main()
        self.assertIn("4267X | HINOJOSA DEL DUQUE", out.getvalue())
        self.assertNotIn("OTRA", out.getvalue())   # solo provincia de Córdoba


class TestSentinel(unittest.TestCase):
    def test_flujo_completo(self):
        d, cfg = config_temporal()
        s2 = cargar("scraper_sentinel2", cfg, d)
        r = Router({})
        with mock.patch("urllib.request.urlopen", r):
            with self.assertRaises(SystemExit) as c:
                s2.main()
        self.assertEqual(c.exception.code, 0)
        j = json.loads((Path(d) / "sentinel2.json").read_text(encoding="utf-8"))
        self.assertEqual(j["meta"]["estado"], "ok")
        self.assertEqual(j["indices"]["semaforo"], "VERDE")
        self.assertEqual(j["indices"]["ndwi_medio"], 0.45)
        self.assertTrue((Path(d) / "sentinel2_thumb.jpg").read_bytes().startswith(b"\xff\xd8"))

    def test_credenciales_malas(self):
        d, cfg = config_temporal({"sentinel2_client_secret": "otro"})
        s2 = cargar("scraper_sentinel2", cfg, d)
        with mock.patch("urllib.request.urlopen", Router({})):
            with self.assertRaises(urllib.error.HTTPError):
                s2.main()
        self.assertFalse((Path(d) / "sentinel2.json").exists())   # no deja un fichero a medias


class TestComprobar(unittest.TestCase):
    def test_todo_correcto(self):
        d, cfg = config_temporal()
        os.environ["HIDRICO_CONFIG"] = str(cfg)
        sys.modules.pop("comprobar", None)
        c = __import__("comprobar")
        r = Router({"4267X": obs_horas("HINOJOSA DEL DUQUE", ["0.0"] * 24, "4267X"),
                    "5390Y": obs_horas("VILLANUEVA DE CÓRDOBA", ["0.0"] * 24, "5390Y")})

        def abrir(req, context=None, timeout=None):
            url = req.full_url if hasattr(req, "full_url") else req
            if url.startswith("https://") and url.count("/") == 3:   # página principal de un dominio
                return Resp(b"<html>")
            return r(req, context, timeout)
        c.time.sleep = lambda s: None
        with mock.patch("urllib.request.urlopen", abrir), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            c.paso_config(); c.paso_red(); c.paso_copernicus(json.loads(cfg.read_text())); c.paso_aemet(json.loads(cfg.read_text()))
        self.assertEqual(c.fallos, 0, out.getvalue())
        self.assertNotIn("SECRETO-S2", out.getvalue())
        self.assertNotIn("CLAVE-AEMET-DE-PRUEBA", out.getvalue())

    def test_detecta_fallos(self):
        d, cfg = config_temporal({"sentinel2_client_secret": "mal", "aemet_api_key": "mala"})
        os.environ["HIDRICO_CONFIG"] = str(cfg)
        sys.modules.pop("comprobar", None)
        c = __import__("comprobar")
        c.time.sleep = lambda s: None
        with mock.patch("urllib.request.urlopen", Router({})), mock.patch("sys.stdout", new_callable=io.StringIO) as out:
            conf = json.loads(cfg.read_text())
            c.paso_copernicus(conf); c.paso_aemet(conf)
        self.assertGreaterEqual(c.fallos, 2, out.getvalue())
        self.assertNotIn("mala", out.getvalue().replace("rechazada", ""))


class TestEstaticas(unittest.TestCase):
    SCRIPTS = ["scraper_aemet.py", "scraper_sentinel2.py", "scraper_sira.py", "scraper_sinac.py",
               "scraper_embalses.py", "scraper_saih.py", "alertas.py", "comprobar.py"]

    def test_compilan_y_python39(self):
        """Los scripts con anotaciones 'X | None' deben llevar 'from __future__ import annotations' (Python 3.9)."""
        for f in self.SCRIPTS:
            src = (RAIZ / f).read_text(encoding="utf-8")
            ast.parse(src)
            usa_barra = any(isinstance(n, ast.BinOp) and isinstance(n.op, ast.BitOr)
                            for fn in ast.walk(ast.parse(src)) if isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                            for a in [fn.returns] + [x.annotation for x in fn.args.args] if a is not None
                            for n in ast.walk(a))
            if usa_barra:
                self.assertIn("from __future__ import annotations", src, f)

    def test_sin_tls_inseguro_por_defecto(self):
        for f in ("scraper_aemet.py", "scraper_sentinel2.py", "comprobar.py"):
            src = (RAIZ / f).read_text(encoding="utf-8")
            self.assertEqual(src.count("_create_unverified_context"), 1, f)
            self.assertIn("HIDRICO_TLS_INSEGURO", src, f)

    def test_config_ejemplo(self):
        c = json.loads((RAIZ / "config.example.json").read_text(encoding="utf-8"))
        for k in ("aemet_api_key", "sentinel2_client_id", "sentinel2_client_secret", "sentinel2_bbox_la_colada"):
            self.assertIn(k, c)
        self.assertNotIn("config.json", [p.name for p in RAIZ.glob("config.json")])   # el paquete no lleva claves

    def test_sin_claves_en_el_paquete(self):
        for p in RAIZ.rglob("*"):
            if p.is_file() and p.suffix in (".py", ".json", ".sh", ".md", ".html") and "pruebas" not in p.parts:
                t = p.read_text(encoding="utf-8", errors="ignore")
                self.assertNotIn("CLAVE-AEMET", t, p)


if __name__ == "__main__":
    unittest.main(verbosity=2)
