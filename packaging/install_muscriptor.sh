#!/bin/bash
# Instala Muscriptor (MIT, Kyutai x Mirelo) en un entorno propio que usa Musamy.
# Va aparte porque necesita PyTorch (~1 GB) y no tiene sentido meterlo en la app.
set -euo pipefail
ENV="$HOME/Library/Application Support/Musamy/muscriptor-env"
command -v uv >/dev/null || { echo "Falta uv: curl -LsSf https://astral.sh/uv/install.sh | sh"; exit 1; }
command -v ffmpeg >/dev/null || echo "Aviso: falta ffmpeg (brew install ffmpeg)"
mkdir -p "$(dirname "$ENV")"
[ -x "$ENV/bin/python" ] || uv venv --python 3.12 "$ENV"
uv pip install --python "$ENV/bin/python" --upgrade muscriptor
"$ENV/bin/python" -c "import muscriptor, torch; print('Muscriptor listo · GPU (MPS):', torch.backends.mps.is_available())"
