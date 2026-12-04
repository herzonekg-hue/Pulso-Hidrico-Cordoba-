#!/usr/bin/env bash
# AQUASALUD NORTE — instalación en servidor Linux (Debian/Ubuntu o similar con cron).
# Uso:  sudo ./instalar.sh [carpeta_web] [carpeta_app]
# Por defecto: web en /var/www/html/aquasalud  y  app en /opt/aquasalud-norte
# Se puede ejecutar de nuevo sin riesgo: nunca pisa config.json ni los datos ya publicados.
set -euo pipefail

WEB_DIR="${1:-/var/www/html/aquasalud}"
APP_DIR="${2:-/opt/aquasalud-norte}"
USUARIO="${SUDO_USER:-$(whoami)}"
ORIGEN="$(cd "$(dirname "$0")" && pwd)"
CRON="${AQUASALUD_CRON_FILE:-/etc/cron.d/aquasalud-norte}"

echo "=== AQUASALUD NORTE — instalación ==="
echo "  Carpeta web: $WEB_DIR"
echo "  Carpeta app: $APP_DIR"
echo "  Usuario de los procesos: $USUARIO"
echo

[ "$(id -u)" -eq 0 ] || { echo "ERROR: ejecutar con sudo"; exit 1; }
command -v python3 >/dev/null || { echo "ERROR: falta python3"; exit 1; }
python3 -c "import sys; assert sys.version_info >= (3,9)" || { echo "ERROR: se necesita Python 3.9 o superior"; exit 1; }
python3 -m venv --help >/dev/null 2>&1 || { echo "ERROR: falta el módulo venv. En Debian/Ubuntu: apt install python3-venv"; exit 1; }
id "$USUARIO" >/dev/null 2>&1 || { echo "ERROR: el usuario $USUARIO no existe"; exit 1; }

mkdir -p "$APP_DIR" "$WEB_DIR/data"

# ── Programas ─────────────────────────────────────────────────────────────────
for f in scraper_aemet.py scraper_sentinel2.py scraper_sira.py scraper_sinac.py scraper_embalses.py \
         scraper_saih.py alertas.py comprobar.py; do
  cp "$ORIGEN/$f" "$APP_DIR/"
done
cp "$ORIGEN/config.example.json" "$APP_DIR/config.example.json"

# ── Panel web (solo ficheros estáticos) ───────────────────────────────────────
cp "$ORIGEN/index.html" "$ORIGEN/embalses_cordoba.html" "$WEB_DIR/"
# Datos iniciales para que el panel arranque; los que ya existan NO se pisan
for f in "$ORIGEN"/data/*; do cp -n "$f" "$WEB_DIR/data/" 2>/dev/null || true; done

# ── Configuración (nunca se pisa) ─────────────────────────────────────────────
if [ ! -f "$APP_DIR/config.json" ]; then
  cp "$ORIGEN/config.example.json" "$APP_DIR/config.json"
  echo "⚠  Creado $APP_DIR/config.json: hay que rellenarlo con las claves que entrega Antonio."
else
  echo "   config.json ya existe: no se toca."
fi
chmod 600 "$APP_DIR/config.json"

# ── Entorno Python propio ─────────────────────────────────────────────────────
python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install --quiet --upgrade pip
"$APP_DIR/venv/bin/pip" install --quiet requests beautifulsoup4 lxml

PYTHON="$APP_DIR/venv/bin/python"
CONF="$APP_DIR/config.json"
ENVV="HIDRICO_SALIDA=$WEB_DIR/data HIDRICO_CONFIG=$CONF"

# ── Cron ──────────────────────────────────────────────────────────────────────
cat > "$CRON" <<CRONEOF
# AQUASALUD NORTE — actualización automática de datos (generado por instalar.sh)
SHELL=/bin/bash
PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

# SIRA Guadiana (La Colada E2-40 y sonda EAA-421): cada 10 minutos
*/10 * * * * $USUARIO $ENVV $PYTHON $APP_DIR/scraper_sira.py >> $APP_DIR/sira.log 2>&1
# Embalses de Córdoba (SAIH Guadalquivir + La Colada): cada 10 minutos
3-59/10 * * * * $USUARIO $ENVV $PYTHON $APP_DIR/scraper_embalses.py >> $APP_DIR/embalses.log 2>&1
# AEMET (meteorología y riesgo de arrastre): cada 30 minutos. Necesita aemet_api_key
*/30 * * * * $USUARIO $ENVV $PYTHON $APP_DIR/scraper_aemet.py >> $APP_DIR/aemet.log 2>&1
# SINAC (calidad del agua de consumo): 06:00 y 18:00
0 6,18 * * * $USUARIO $ENVV $PYTHON $APP_DIR/scraper_sinac.py >> $APP_DIR/sinac.log 2>&1
# Sentinel-2 (La Colada): una vez al día a las 08:00. Necesita las claves de Copernicus
0 8 * * * $USUARIO $ENVV $PYTHON $APP_DIR/scraper_sentinel2.py >> $APP_DIR/sentinel2.log 2>&1

# DESACTIVADOS a propósito. Necesitan listas de embalses y umbrales que no están en config.json;
# los sustituye scraper_embalses.py. NO activarlos sin hablar con Antonio.
#*/15 * * * * $USUARIO $ENVV $PYTHON $APP_DIR/scraper_saih.py >> $APP_DIR/saih.log 2>&1
#*/15 * * * * $USUARIO $ENVV $PYTHON $APP_DIR/alertas.py >> $APP_DIR/alertas.log 2>&1
CRONEOF

# Actualización diaria desde GitHub: solo si esta carpeta es un clon del repositorio
if [ -d "$ORIGEN/.git" ]; then
  echo "# Actualización automática diaria (03:30) desde la rama produccion" >> "$CRON"
  echo "30 3 * * * root SUDO_USER=$USUARIO $ORIGEN/actualizar.sh" >> "$CRON"
fi
chmod 644 "$CRON"

# ── Rotación de registros (para que no crezcan sin límite) ────────────────────
if [ -d /etc/logrotate.d ] && [ -w /etc/logrotate.d ]; then
cat > /etc/logrotate.d/aquasalud-norte <<LREOF
$APP_DIR/*.log {
    weekly
    rotate 4
    compress
    missingok
    notifempty
    copytruncate
}
LREOF
fi

chown -R "$USUARIO" "$APP_DIR" "$WEB_DIR"

# ── Primera lectura de datos que no necesitan claves ──────────────────────────
echo
echo "Primera lectura (SIRA y embalses, no necesitan claves)…"
for s in scraper_sira scraper_embalses; do
  if sudo -u "$USUARIO" env HIDRICO_SALIDA="$WEB_DIR/data" HIDRICO_CONFIG="$CONF" "$PYTHON" "$APP_DIR/$s.py" >> "$APP_DIR/${s#scraper_}.log" 2>&1; then
    echo "  ✓ $s"
  else
    echo "  ✗ $s falló: ver $APP_DIR/${s#scraper_}.log (puede ser una caída momentánea de la fuente; el cron lo reintenta)"
  fi
done

cat <<FIN

=== Instalación completada ===
Siguientes pasos:
  1. Rellenar $CONF con las claves que entrega Antonio (editar con nano; no copiar claves a ningún otro sitio).
  2. Ejecutar la comprobación (prueba real con las claves):
       sudo -u $USUARIO $PYTHON $APP_DIR/comprobar.py
     Debe terminar con "TODO CORRECTO.". Si hay líneas FALLO, ver el apartado de problemas del documento.
  3. Abrir la web:  http://<servidor>/aquasalud/
FIN
