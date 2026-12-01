# Musamy

Piano roll vertical para macOS.

![Musamy](docs/screenshot.png)

Abre un archivo `.mid` y muestra las notas cayendo sobre un teclado de 88 teclas. Suena en tiempo real con FluidSynth y un banco de sonidos General MIDI. Puedes:

- ocultar y silenciar instrumentos (por ejemplo, quitar el violonchelo y quedarte con el resto),
- cambiar el instrumento de cada pista,
- conectar tu piano MIDI, ver lo que tocas en tiempo real y que suene con cualquier instrumento,
- grabar lo que tocas encima de la canción o desde cero,
- editar notas (mover, alargar, añadir, borrar, deshacer) y guardar el resultado como `.mid`,
- convertir una canción a MIDI desde un enlace de YouTube, Spotify o SoundCloud, o desde un mp3, con [Muscriptor](https://github.com/muscriptor/muscriptor).

## Instalación (macOS)

```bash
brew install fluid-synth
uv venv -p 3.12 .venv
uv pip install -p .venv -r requirements.txt
mkdir -p soundfonts
curl -L -o soundfonts/GeneralUser-GS.sf2 \
  https://github.com/mrbumpy409/GeneralUser-GS/raw/main/GeneralUser-GS.sf2
```

La app busca el banco de sonidos (`.sf2` o `.sf3`) en `soundfonts/`, en `~/Library/Audio/Sounds/Banks` o en la ruta de la variable `PIANOROLL_SF2`. Si no lo encuentra, funciona en silencio y te avisa.

## App para Mac

```bash
./packaging/build_app.sh
```

Pasa los tests, genera el icono, compila `Musamy.app` con PyInstaller y la instala en `/Applications`. La app lleva dentro Python, las librerías, FluidSynth y el banco de sonidos. **Vuelve a ejecutarlo cada vez que cambies el código**, porque la app guarda una copia congelada.

- Registro del cable MIDI: `~/Library/Logs/Musamy/midi_input.log`
- Grabaciones nuevas: `~/Music/Musamy/`
- Para abrir un `.mid` con Musamy: clic derecho > Abrir con > Musamy

## Importar canciones (audio a MIDI con Muscriptor)

Pulsa **I** (o el botón *Importar canción*) y pega un enlace de **YouTube, Spotify o SoundCloud**. Si ya lo tienes copiado, el cuadro lo rellena solo y te dice qué ha detectado. También puedes **arrastrar un mp3** (o wav, m4a, flac…) a la ventana, o abrirlo con clic derecho > Abrir con > Musamy: se convierte directamente.

- **Spotify** no permite descargar su audio, así que Musamy lee el título y el artista y busca la misma canción en YouTube. Solo enlaces de canciones, no listas ni álbumes.
- **Calidad:** Rápido (small, ~100M), Equilibrado (medium, ~300M) o Máxima calidad (large, ~1.3B). Usa la GPU del Mac (MPS).
- **Solo piano:** obliga al modelo a transcribirlo todo como piano, útil para sacar una canción para tocarla.
- El MIDI se guarda en `~/Music/Musamy/Transcripciones/` y se abre solo. Si conviertes lo mismo otra vez, sale al instante desde la caché (`~/Library/Caches/Musamy/`).

Mejoras sobre Muscriptor (en `muscriptor_worker.py`):

- **Dinámica:** Muscriptor escribe todas las notas con velocity 100. Musamy estima la fuerza de cada nota a partir de la energía de su fundamental y sus armónicos en el ataque.
- **Modo solo piano**, **caché**, **progreso** por fragmentos y **cancelación** con Esc.

### Instalación (una vez)

```bash
brew install ffmpeg
./packaging/install_muscriptor.sh   # entorno aparte con PyTorch (~1 GB)
```

Muscriptor va en su propio entorno (`~/Library/Application Support/Musamy/muscriptor-env`), y Musamy lo llama como un proceso aparte. Así la app sigue pesando unos 75 MB en lugar de más de 1 GB.

### Token de Hugging Face

Los pesos de Muscriptor están en Hugging Face y piden aceptar su licencia, así que hace falta un token **tuyo**. Este repositorio no incluye ninguno.

1. Crea una cuenta en [huggingface.co/join](https://huggingface.co/join).
2. Acepta la licencia de cada modelo que quieras usar. Es gratis y el acceso es inmediato. En *I am a* elige *Musician*.
   - [muscriptor-small](https://huggingface.co/MuScriptor/muscriptor-small): *Rápido*
   - [muscriptor-medium](https://huggingface.co/MuScriptor/muscriptor-medium): *Equilibrado*
   - [muscriptor-large](https://huggingface.co/MuScriptor/muscriptor-large): *Máxima calidad*
3. Crea un token de tipo **Read** en [huggingface.co/settings/tokens](https://huggingface.co/settings/tokens) y cópialo (empieza por `hf_`).
4. En Musamy, pulsa **I** e intenta convertir algo. Se abrirá el cuadro *Acceso a Muscriptor*: pega el token con Cmd+V y pulsa Enter.

Musamy lo guarda donde lo guarda la propia herramienta de Hugging Face, en `~/.cache/huggingface/token`, fuera de este proyecto. No hace falta volver a ponerlo. Si eliges un modelo cuya licencia no has aceptado, Musamy usa el más parecido que sí la tenga y te lo indica.

También puedes configurarlo desde la terminal:

```bash
"$HOME/Library/Application Support/Musamy/muscriptor-env/bin/hf" auth login
# o, solo para una sesión:
export HF_TOKEN=hf_...
```

El token es como una contraseña: no lo subas a ningún repositorio ni lo pegues en chats. Si se filtra, bórralo en la página de tokens y crea otro.

Licencias: el código de Muscriptor es MIT. Los pesos son **CC BY-NC 4.0**, solo uso no comercial, y sus condiciones prohíben transcribir música sobre la que no tengas derechos. Descargar audio de YouTube, Spotify o SoundCloud también es responsabilidad de quien lo usa.

## Uso desde la terminal

```bash
.venv/bin/python piano_roll.py cancion.mid
```

También puedes abrirla sin argumentos y arrastrar un `.mid` a la ventana, o pulsar `O`.

### Panel izquierdo

- **Instrumentos.** Clic en el cuadro de color para ocultar y silenciar ese instrumento. Clic en el nombre del instrumento (`›`) para cambiarlo. Clic en la fila para elegir la pista donde se añaden las notas nuevas.
- **Tu piano (MIDI).** *Entrada* va pasando por los dispositivos MIDI conectados; al arrancar se conecta el primero. *Sonido* es el instrumento con el que suena tu piano.
- **Grabar.** Arranca la reproducción y graba lo que tocas, con pedal incluido. Al parar, la toma aparece como una pista nueva («Grabación 1», «Grabación 2»…).
- **Guardar .mid.** Guarda como `<nombre>_editado.mid` junto al original, o en `~/Music/Musamy/` si empezaste desde cero.

Lo que tocas aparece en naranja, subiendo desde el teclado. Con el pedal de sustain pisado, la nota sigue creciendo mientras suena y se enciende el indicador **PEDAL**. Al grabar, el pedal se convierte en duración: cada nota dura lo que sonó.

Si tu piano manda cada nota por dos canales (como el Yamaha Clavinova CLP-820), la app ignora la copia. En el CLP-820, el interruptor **HOST SELECT** de atrás tiene que estar en **MIDI**; si no, sus conectores MIDI no envían nada. Envía por dos canales solo en **modo Dual** (dos sonidos a la vez); sin Dual, el cable pasa la mitad de datos.

Todo lo que llega por el cable se guarda en `~/Library/Logs/Musamy/midi_input.log` (se vacía al arrancar). Las copias ignoradas aparecen marcadas `DUP`. Sirve para ver si a una nota colgada le faltó el mensaje de soltar.

### Teclas

| Tecla | Acción |
|---|---|
| Espacio | Reproducir / pausar |
| ↑ ↓ / rueda del ratón | Avanzar / retroceder |
| + / - | Zoom vertical |
| [ / ] | Velocidad (0.25x a 4x) |
| R | Empezar / parar grabación |
| S | Guardar `.mid` |
| N | Nuevo: sale de la canción actual y deja el lienzo vacío (si hay cambios sin guardar, pulsa dos veces) |
| P | Silencio: corta cualquier nota que se haya quedado colgada |
| G | Rejilla de edición: libre, 1 pulso, 1/2, 1/4 |
| Tab | Mostrar / ocultar el panel |
| Inicio | Volver al principio |
| Clic en la barra superior | Saltar a ese punto |
| E | Exportar la canción como PNG |
| I | Importar canción: enlace de YouTube/Spotify/SoundCloud o audio, a MIDI |
| O | Abrir un .mid o un audio |
| H | Mostrar / ocultar ayuda |

### Editar notas (en pausa)

| Acción | Cómo |
|---|---|
| Mover nota (tiempo y tono) | Arrastrarla |
| Cambiar duración | Cmd + arrastrar la nota (desde cualquier punto), o arrastrar su borde superior |
| Dibujar nota | Cmd + arrastrar en un hueco: empieza donde pinchas y termina donde sueltas |
| Nota nueva | Doble clic en un hueco |
| Borrar | Seleccionar y pulsar Supr |
| Deshacer | Cmd+Z |
| Oír una nota | Clic en el teclado de la pantalla |

## Archivos

| Archivo | Qué hace |
|---|---|
| `piano_roll.py` | Ventana, panel, selector de instrumentos, ratón y teclas |
| `roll.py` | Dibujo del piano roll y geometría para editar |
| `engine.py` | FluidSynth en tiempo real y reproductor (planificador de ~1 ms) |
| `live.py` | Entrada MIDI del piano y grabación |
| `editor.py` | Operaciones de edición con deshacer |
| `midi_parser.py` | Modelo de la canción; leer y guardar `.mid` |
| `gm.py` | Nombres de los 128 instrumentos General MIDI |
| `keyboard.py` | Posición de cada tecla |
| `importer.py` | Detecta el enlace o archivo, descarga con yt-dlp y lanza la transcripción |
| `muscriptor_worker.py` | Corre en el entorno de Muscriptor: transcribe, estima la dinámica e informa del progreso |
| `packaging/` | Compilar e instalar `Musamy.app`, el icono e instalar Muscriptor |

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
# los del worker, con el Python de Muscriptor:
"$HOME/Library/Application Support/Musamy/muscriptor-env/bin/python" -m unittest tests.test_worker
```

## Créditos

- [Muscriptor](https://github.com/muscriptor/muscriptor) de Kyutai y Mirelo (código MIT, pesos CC BY-NC 4.0)
- [FluidSynth](https://www.fluidsynth.org/) (LGPL) y el banco de sonidos [GeneralUser GS](https://github.com/mrbumpy409/GeneralUser-GS)
- [yt-dlp](https://github.com/yt-dlp/yt-dlp), [mido](https://github.com/mido/mido), [python-rtmidi](https://github.com/SpotlightKid/python-rtmidi) y [pygame-ce](https://github.com/pygame-community/pygame-ce)
