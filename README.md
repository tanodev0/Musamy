# Musamy

Piano roll vertical para macOS.

![Musamy](docs/screenshot.png)

Abre un archivo `.mid` y muestra las notas cayendo sobre un teclado de 88 teclas. Suena en tiempo real con FluidSynth y un banco de sonidos General MIDI. Puedes:

- ocultar y silenciar instrumentos (por ejemplo, quitar el violonchelo y quedarte con el resto),
- cambiar el instrumento de cada pista,
- conectar tu piano MIDI, ver lo que tocas en tiempo real y que suene con cualquier instrumento,
- grabar lo que tocas encima de la canción o desde cero,
- editar notas (mover, alargar, añadir, borrar, deshacer) y guardar el resultado como `.mid`.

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
| O | Abrir otro archivo |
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

## Tests

```bash
.venv/bin/python -m unittest discover -s tests
```
