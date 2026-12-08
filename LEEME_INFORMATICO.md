# AQUASALUD NORTE — Guía de instalación para el informático

**AGS Norte de Córdoba · versión 4 de diciembre de 2026** (la guía completa en Word y PDF la entrega Antonio con el zip del servidor).

Panel web estático (solo ficheros) que muestra embalses, sonda EAA-421 (SIRA), calidad del agua de consumo (SINAC), meteorología (AEMET) y Sentinel-2 de La Colada. Los programas de descarga corren por cron y escriben JSON en la carpeta web. No hay base de datos ni servicios permanentes.

## Requisitos
- Linux con cron (Debian/Ubuntu). Python 3.9 o superior y `python3-venv`.
- Servidor web (Apache/Nginx) sirviendo `/var/www/html/aquasalud` como estático.
- Salida HTTPS (443) a: www.chguadalquivir.es, www.embalses.net, sinac.sanidad.gob.es, opendata.aemet.es, www.siraguadiana.com, identity.dataspace.copernicus.eu, catalogue.dataspace.copernicus.eu, sh.dataspace.copernicus.eu.

## Instalación
```bash
sudo ./instalar.sh /var/www/html/aquasalud /opt/aquasalud-norte
sudo nano /opt/aquasalud-norte/config.json      # claves que entrega Antonio por canal seguro
sudo /opt/aquasalud-norte/venv/bin/python /opt/aquasalud-norte/comprobar.py   # debe acabar en "TODO CORRECTO."
```
`config.json` (permiso 600, nunca a GitHub ni a la carpeta web) necesita: `aemet_api_key`, `sentinel2_client_id`, `sentinel2_client_secret`. El resto se deja como está.

## Tareas programadas (cron)
| Tarea | Frecuencia | Salida (data/) | Clave |
|---|---|---|---|
| SIRA (La Colada, EAA-421) | 10 min | sira.json | no |
| Embalses (SAIH) | 10 min | embalses.json | no |
| AEMET | 30 min | meteo.json | AEMET |
| SINAC | 06:00 y 18:00 | sinac_calidad.json | no |
| Sentinel-2 | 08:00 | sentinel2.json | Copernicus |

`scraper_saih.py` y `alertas.py` quedan desactivados (comentados) a propósito: necesitan listas que no están en `config.json` y los sustituye `scraper_embalses.py`.

## Estaciones AEMET
Por defecto no hay ninguna: Hinojosa del Duque y Villanueva de Córdoba se retiraron porque no representan la cuenca vertiente a La Colada (Guadarramilla y Guadamatilla). La lluvia del panel viene de la estación SIRA EM2-05 (Pozoblanco). El programa descarta cualquier estación cuyo nombre devuelto no coincida. Para añadir: `scraper_aemet.py --listar-estaciones` y copiarlas a `aemet_estaciones` en `config.json`.

## Problemas frecuentes
- **Dominio con FALLO en comprobar.py:** abrir en cortafuegos (443).
- **CERTIFICATE_VERIFY_FAILED:** red con inspección TLS; instalar la CA de la organización. Último recurso: `HIDRICO_TLS_INSEGURO=1` en las líneas de cron (avisar a Antonio).
- **Copernicus HTTP 401:** Client ID o Secret incorrectos.
- **aemet.log «ha rechazado la clave»:** Antonio pide otra con el mismo correo (la clave no caduca según las FAQ oficiales de AEMET).
- **Sentinel-2 «sin imagen»:** normal con nubes; se conserva el último valor.
- Registros: `/opt/aquasalud-norte/*.log` (rotan solos).

## Actualizar
`actualizar.sh` (cron diario 03:30, solo si esta carpeta es un clon de git) descarga la rama `produccion` y relanza `instalar.sh`; no toca `config.json` ni los datos.

## Reglas
- Un NO APTA de SINAC nunca se publica: el panel muestra «En verificación» y se envía alerta interna a Antonio. No modificar esa lógica.
- config.json y claves nunca a GitHub. AQUADATA nunca como fuente.

## Pruebas
`python3 pruebas/test_offline.py` (15 pruebas sin red) y `python3 pruebas/test_zonas.py`.
