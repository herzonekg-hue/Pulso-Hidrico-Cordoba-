#!/usr/bin/env bash
# Actualiza el servidor desde la rama "produccion" del repositorio (solo cambios ya probados).
# Lo lanza el cron a diario como root (ver instalar.sh). No toca config.json ni los datos publicados.
set -euo pipefail
cd "$(dirname "$0")"
[ -d .git ] || { echo "$(date '+%F %T') esta carpeta no es un clon de git: nada que actualizar" >> actualizar.log; exit 0; }
G="git -c safe.directory=$(pwd)"
$G fetch -q origin produccion
if [ "$($G rev-parse HEAD)" != "$($G rev-parse origin/produccion)" ]; then
  $G merge -q --ff-only origin/produccion
  ./instalar.sh >> actualizar.log 2>&1
  echo "$(date '+%F %T') actualizado a $($G rev-parse --short HEAD)" >> actualizar.log
fi
