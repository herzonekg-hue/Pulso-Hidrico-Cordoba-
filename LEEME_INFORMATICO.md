# AQUASALUD NORTE — Guía de instalación para el informático

**AGS Norte de Córdoba · Versión 25 de noviembre de 2026**

Panel web de inteligencia hídrico-sanitaria para los 27 municipios del norte de Córdoba. Muestra en tiempo real calidad del agua de consumo (SINAC), estado de embalses y ríos (SAIH), meteorología (AEMET), teledetección del embalse de La Colada (Sentinel-2) y calidad fisicoquímica (SIRA Guadiana).

---

## 1. Arquitectura

```
Servidor AGS (cron)
  ├── scraper_saih.py       → data/datos.json  + data/serie.json
  ├── scraper_sinac.py      → data/sinac_calidad.json
  ├── scraper_aemet.py      → data/aemet.json
  ├── scraper_sira.py       → data/sira.json
  ├── scraper_sentinel2.py  → data/sentinel2.json + data/sentinel2_thumb.jpg
  ├── alertas.py            → (lee datos.json, envía avisos si umbral cruzado)
  └── config.json           ← NUNCA en la carpeta web ni en GitHub

Carpeta web (Apache/Nginx)
  ├── index.html            ← panel estático, sin backend
  └── data/                 ← los scrapers escriben aquí cada X minutos
```

**El panel es 100 % estático.** El servidor web solo necesita servir archivos. No hace falta PHP, Node ni ningún backend. Los scrapers corren como cron en el servidor AGS y escriben JSON en la carpeta web.

---

## 2. Requisitos del servidor

| Componente | Versión mínima | Notas |
|---|---|---|
| Linux | cualquiera con systemd | Probado en Ubuntu 22.04 y Debian 12 |
| Python | 3.9 | Se instala un venv propio, no afecta al sistema |
| Servidor web | Apache 2 / Nginx | Solo ficheros estáticos. Puerto 80 o 443 |
| Acceso HTTPS saliente | — | Ver dominios en sección 4 |

**Windows:** el código Python es válido pero `instalar.sh` no funciona. Hay que crear el entorno virtual a mano y usar el Programador de tareas en lugar de cron.

---

## 3. Instalación

```bash
sudo bash instalar.sh /var/www/html/aquasalud /opt/aquasalud-norte
```

El script hace todo automáticamente:
- Copia los 6 scrapers y alertas.py a `/opt/aquasalud-norte/`
- Publica `index.html` y el esqueleto de datos en `/var/www/html/aquasalud/`
- Crea un entorno virtual Python con `requests`, `beautifulsoup4`, `lxml`
- Instala el cron en `/etc/cron.d/aquasalud-norte`
- Lanza una primera lectura del SAIH
- Crea `config.json` (si no existe ya) con plantilla vacía

**Después de instalar, editar config.json:**

```bash
nano /opt/aquasalud-norte/config.json
```

---

## 4. Dominios que el servidor debe poder alcanzar (HTTPS saliente)

| Dominio | Para qué | Scraper |
|---|---|---|
| `www.chguadalquivir.es` | Embalses y ríos | scraper_saih.py |
| `www.embalses.net` | Respaldo La Colada | scraper_saih.py |
| `sinac.sanidad.gob.es` | Calidad agua consumo | scraper_sinac.py |
| `opendata.aemet.es` | Meteorología | scraper_aemet.py |
| `www.siraguadiana.com` | Calidad fisicoquímica | scraper_sira.py |
| `identity.dataspace.copernicus.eu` | OAuth Sentinel-2 | scraper_sentinel2.py |
| `catalogue.dataspace.copernicus.eu` | Catálogo imágenes | scraper_sentinel2.py |
| `sh.dataspace.copernicus.eu` | Estadísticas + imágenes | scraper_sentinel2.py |
| El servidor ntfy o SMTP configurado | Alertas | alertas.py |

Si hay cortafuegos, hay que abrir estos dominios en salida HTTPS (puerto 443).

---

## 5. Configuración — config.json

Este archivo **nunca debe publicarse en la web ni subirse a GitHub**. Contiene claves privadas.

```jsonc
{
  "aemet_api_key": "...",              // Clave AEMET API (Junta de Andalucía)

  // Alertas por ntfy (push al móvil sin cuenta)
  "ntfy_topic": "...",                 // Tema largo y privado, ej: aquasalud-norte-xk7m9p
  "ntfy_server": "https://ntfy.sh",   // O servidor ntfy propio

  // Alertas por correo (alternativa o complemento a ntfy)
  "correo_smtp": "smtp.juntadeandalucia.es",
  "correo_puerto": 587,
  "correo_usuario": "...",
  "correo_password": "...",
  "correo_destino": "antonio.gonzalez.caballero.sspa@juntadeandalucia.es",

  // Sentinel-2 — Copernicus Data Space Ecosystem (cliente OAuth "aquasalud-norte-2")
  // Los valores reales los entrega Antonio por canal seguro. NUNCA escribirlos en este archivo ni en GitHub.
  "sentinel2_client_id": "PEDIR_A_ANTONIO",
  "sentinel2_client_secret": "PEDIR_A_ANTONIO",
  "sentinel2_bbox_la_colada": [-5.04, 38.47, -4.96, 38.56],
  "sentinel2_instance_id": "aquasalud-norte"
}
```

> **Las claves (AEMET, Sentinel-2, avisos) las entrega Antonio por canal seguro; no están en el repositorio.** Sin ellas, SAIH, SIRA y embalses funcionan igual; solo AEMET y Sentinel-2 las necesitan.

---

## 6. Cron instalado

```
*/10 * * * *   SIRA Guadiana  (La Colada E2-40 y sonda EAA-421)
*/10 * * * *   Embalses       (SAIH Guadalquivir + La Colada)
*/15 * * * *   SAIH + AEMET + alertas
0 6,18 * * *   SINAC          (dos veces al día)
0 8   * * *    Sentinel-2     (máx. una imagen cada 5 días)
30 3  * * *    actualizar.sh  (descarga la rama "produccion" y aplica cambios; no toca config.json)
```

---

## 7. Regla de seguridad inamovible — NO APTA

**Esta regla nunca debe modificarse.** Si un análisis SINAC devuelve "no apta", el panel **no muestra ningún color rojo al ciudadano**. En su lugar:

- Vista ciudadana: muestra ÁMBAR con el texto "En verificación"
- El scraper envía una alerta interna (ntfy + correo) a Antonio González Caballero
- Nada se publica hasta que el técnico lo revise

Esta lógica está implementada en `scraper_sinac.py` (función `enviar_alerta_interna`) y en `index.html` (función `aplicarReglaRojo`). No tocar.

---

## 8. Actualizar el código (cuando llegue una nueva versión)

Como el informático tiene acceso al servidor pero Antonio no tiene acceso remoto después del despliegue, el proceso de actualización es:

```bash
# 1. En el servidor, descargar la nueva versión del repositorio
cd /tmp
git clone https://github.com/herzonekg-hue/Pulso-Hidrico-Cordoba- aquasalud-nueva
# (o git pull si ya lo tienes clonado)

# 2. Copiar los scripts actualizados (nunca tocar config.json)
cp aquasalud-nueva/scraper_*.py /opt/aquasalud-norte/
cp aquasalud-nueva/alertas.py   /opt/aquasalud-norte/
cp aquasalud-nueva/index.html   /var/www/html/aquasalud/

# 3. Verificar sintaxis
/opt/aquasalud-norte/venv/bin/python -m py_compile /opt/aquasalud-norte/scraper_saih.py
# (repetir para cada scraper)

# 4. El cron retoma automáticamente en la siguiente pasada. No hace falta reiniciar nada.
```

---

## 9. Logs y diagnóstico

| Log | Ruta | Qué buscar |
|---|---|---|
| SAIH | `/opt/aquasalud-norte/saih.log` | "datos.json actualizado: 15 embalses" |
| SINAC | `/opt/aquasalud-norte/sinac.log` | "sinac_calidad.json actualizado: 27 municipios" |
| AEMET | `/opt/aquasalud-norte/aemet.log` | "aemet.json actualizado" |
| Sentinel-2 | `/opt/aquasalud-norte/sentinel2.log` | "sentinel2.json actualizado" o "nube > 10 %, sin imagen" |
| SIRA | `/opt/aquasalud-norte/sira.log` | "sira.json actualizado" |
| Alertas | `/opt/aquasalud-norte/alertas.log` | "Alerta enviada" o "Sin cambios" |

**Problemas frecuentes:**

1. **El panel muestra datos de ejemplo** → `datos.json` no está en la carpeta web. Comprobar variable `HIDRICO_SALIDA` en el cron.
2. **SINAC muestra todo en gris** → El scraper no ha corrido o falló. Ver `sinac.log`.
3. **Sentinel-2 no actualiza** → Normal si hay nubes (nube > 10 % descarta la imagen). El último valor se conserva.
4. **El panel muestra horas de antigüedad** → El cron no se ejecuta. `systemctl status cron`.
5. **"EmbalNiv sin filas reconocibles"** → El SAIH cambió el diseño de su página. Contactar con Antonio.

---

## 10. Qué se ha probado y qué no

**Probado (en entorno de desarrollo):**
- Sintaxis de los 6 scrapers y alertas.py
- Scraper SAIH con páginas de ejemplo (fixture)
- Lógica de semáforos y alertas con valores forzados
- Visualización del panel en navegador (móvil y escritorio)
- Workflow CI en GitHub Actions verifica que nada se rompe en cada commit

**Pendiente de probar en servidor real:**
- Descarga real desde chguadalquivir.es, sinac.sanidad.gob.es, opendata.aemet.es, siraguadiana.com
- Autenticación OAuth Sentinel-2 con las claves de producción
- Envío real de alertas por ntfy y correo
- Integración del thumbnail Sentinel-2 en el panel (el panel ya tiene el punto de integración; falta validar con imagen real)

---

## 11. Repositorio

`https://github.com/herzonekg-hue/Pulso-Hidrico-Cordoba-` (hoy **público**; está previsto pasarlo a privado cuando el servidor del área esté funcionando).

El repositorio no contiene `config.json` ni claves. **Cuando pase a privado**, el servidor necesitará una *deploy key* de solo lectura para que `actualizar.sh` siga descargando la rama `produccion`:

```bash
ssh-keygen -t ed25519 -f ~/.ssh/aquasalud_deploy -N ""
# Pegar ~/.ssh/aquasalud_deploy.pub en GitHub > Settings > Deploy keys (sin permiso de escritura)
git remote set-url origin git@github.com:herzonekg-hue/Pulso-Hidrico-Cordoba-.git
# y en ~/.ssh/config:  Host github.com / IdentityFile ~/.ssh/aquasalud_deploy
```

Importante: las instrucciones de actualización de la sección 8 y `actualizar.sh` sirven desde la rama `produccion`, no desde `main`.

*AQUASALUD NORTE — AGS Norte de Córdoba — Antonio González Caballero*

---

## Actualización 24/11/2026: página de embalses y cómo se mantiene

**Qué se instala:** `instalar.sh` copia los scrapers (incluido `scraper_embalses.py`) y las páginas `index.html` y `embalses_cordoba.html` a la web del área, y crea un cron cada 10 minutos para `scraper_sira.py` y `scraper_embalses.py`. Solo Python 3 y servidor web estático; no hay base de datos ni procesos permanentes.

**Qué necesita de Antonio:** un `config.json` con sus claves (nunca a GitHub). Sin claves, los embalses y SIRA funcionan igual; solo Sentinel-2 y AEMET las requieren.

**Cómo se actualiza después:** no hay que rehacer nada a mano. Para recibir cambios, ejecutar `git pull` en la carpeta del repositorio y volver a lanzar `sudo ./instalar.sh` (no pisa `config.json`). Los datos se renuevan solos por cron. Alternativa sin servidor propio: la página ya está publicada en GitHub Pages y se actualiza sola.

**Comprobación de zonas de embalses:** `python pruebas/test_zonas.py` (debe imprimir «Zonas correctas»).

**Actualización automática (sin intervención):** `instalar.sh` deja un cron diario (03:30) que ejecuta `actualizar.sh`: descarga la rama `produccion` y, si hay cambios, los aplica sin tocar `config.json`. Solo se publica en `produccion` lo ya probado, así que el servidor nunca recibe cambios a medias. Registro en `actualizar.log`. Si no se quiere automático, borrar esa línea de `/etc/cron.d/aquasalud-norte`.

---

## Actualización 30/11/2026: estado real y lo que debe saber quien instale

**Qué mantiene la web viva.** GitHub Pages publica la web y GitHub Actions actualiza los datos: SIRA y embalses cada 10 min, SINAC dos veces al día y Sentinel-2 una vez al día. Los fallos de lectura del SAIH son intermitentes y se recuperan solos.

**Qué lee la web.** `embalses.json`, `embalses_serie.json`, `embalses_serie_prov.json`, `sira.json`, `eaa_EAA421_serie.json`, `meteo_caudal_serie.json`, `sinac_calidad.json` y `sentinel2.json`.

**Semáforo de embalses (criterio propio del panel, no es el escenario oficial de sequía).** Más del 90 % verde `#34b36b`; 70-90 % azul `#3b8de0`; 60-70 % violeta `#8e5fd6`; 40-60 % amarillo pistacho `#c9d646`; menos del 40 % rojo `#e5483a`.

**Zonas.** Se asignan por el municipio de la presa (`pruebas/test_zonas.py`). La Colada, Sierra Boyera y Puente Nuevo son Zona Norte. Guadanuño es Zona Capital.

**Credenciales.** El repositorio no contiene claves. En el servidor van en `config.json` (campos `aemet_api_key` y las credenciales Copernicus CDSE `client_id` y `client_secret`). Antonio las entrega por canal seguro, nunca por correo en claro ni por chat. En GitHub están como secretos del repositorio (`SENTINEL2_CLIENT_ID`, `SENTINEL2_CLIENT_SECRET`).

**Scripts antiguos.** `scraper_saih.py` y `alertas.py` necesitan además las listas de embalses, aforos, zonas y umbrales del `config.json` completo de Antonio. Si no se dispone de ellas, comentar sus líneas en `/etc/cron.d/aquasalud-norte`. La web no se ve afectada.

**Alertas NO APTA.** Proceden de `scraper_sinac.py`. El estado NO APTA nunca se publica: solo genera una alerta interna.

**Antes de dar por buena la instalación (30 min).** Comprobar que cargan las dos páginas, que `embalses.json` se actualiza cada 10 min, que `actualizar.log` no da errores y que `config.json` no está en el repositorio.
