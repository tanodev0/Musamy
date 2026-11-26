#!/bin/bash
# Compila Musamy.app y la instala en /Applications.
# Vuelve a ejecutarlo cada vez que cambies el código: la app lleva una copia congelada.
set -euo pipefail
cd "$(dirname "$0")/.."

PY=.venv/bin/python
"$PY" -m unittest discover -s tests -q

# Icono
"$PY" packaging/make_icon.py build/Musamy.png >/dev/null
rm -rf build/Musamy.iconset && mkdir -p build/Musamy.iconset
for sz in 16 32 128 256 512; do
  sips -z $sz $sz build/Musamy.png --out "build/Musamy.iconset/icon_${sz}x${sz}.png" >/dev/null
  d=$((sz * 2))
  sips -z $d $d build/Musamy.png --out "build/Musamy.iconset/icon_${sz}x${sz}@2x.png" >/dev/null
done
iconutil -c icns build/Musamy.iconset -o build/Musamy.icns

# App
"$PY" -m PyInstaller --noconfirm --clean --log-level WARN \
  --distpath dist --workpath build/pyinstaller packaging/Musamy.spec

# Instalar (sustituye la versión anterior)
rm -rf /Applications/Musamy.app
cp -R dist/Musamy.app /Applications/
echo "Instalada: /Applications/Musamy.app"
