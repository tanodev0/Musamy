"""Worker de Musamy para Muscriptor (MIT, Kyutai x Mirelo).

Se ejecuta con el Python del entorno de Muscriptor, no con el de Musamy:

    muscriptor_worker.py transcribe audio.wav salida.mid [--model medium] [--piano-only]
    muscriptor_worker.py login <token de Hugging Face>

Habla con Musamy por stdout, una línea JSON por mensaje:
    {"stage": ..., "progress": 0..1, "detail": ...}   |   {"error": ..., "kind": "auth"}

Mejoras sobre la salida de Muscriptor:
  * Dinámica: Muscriptor escribe todas las notas con velocity 100. Aquí se estima
    la fuerza de cada nota a partir del audio (energía de su fundamental y
    armónicos en el ataque) y se reparte en 25..120 por instrumento.
  * Modo solo piano: restringe el modelo al grupo acoustic_piano.
"""
from __future__ import annotations

import io
import json
import sys

import mido
import numpy as np

DEFAULT_VELOCITY = 90
N_FFT = 4096
HARMONICS = (1, 2, 3, 4)
REPO = "MuScriptor/muscriptor-{}"


def say(**msg):
    print(json.dumps(msg, ensure_ascii=False), flush=True)


# --- dinámica ---------------------------------------------------------------------------
def _harmonic_level(audio, sr, center, pitch, window):
    """Energía de la nota (fundamental + armónicos) en una ventana centrada en `center` s."""
    i = int(center * sr) - N_FFT // 2
    seg = np.zeros(N_FFT)
    lo, hi = max(0, i), min(len(audio), i + N_FFT)
    if hi > lo:
        seg[lo - i:hi - i] = audio[lo:hi]
    spec = np.abs(np.fft.rfft(seg * window))
    f0 = 440.0 * 2 ** ((pitch - 69) / 12)
    level = 0.0
    for k in HARMONICS:
        f = f0 * k
        if f >= sr / 2:
            break
        b = int(round(f / sr * N_FFT))
        level += spec[max(0, b - 1):b + 2].max() / k
    return level


def estimate_velocities(audio, sr, notes):
    """notes = [(pitch, start_s, is_drum)] → velocities (misma orden).

    Mide cuánto sube la energía de la nota justo en el ataque respecto a justo
    antes, y lo reparte por percentiles a 25..120 (así funciona igual con
    grabaciones flojas o fuertes)."""
    audio = np.asarray(audio, dtype=np.float64)
    window = np.hanning(N_FFT)
    rise = []
    for pitch, start, drum in notes:
        if drum:
            rise.append(None)
            continue
        after = max(_harmonic_level(audio, sr, start + dt, pitch, window) for dt in (0.03, 0.06, 0.09))
        before = _harmonic_level(audio, sr, start - 0.08, pitch, window)
        rise.append(20 * np.log10(max(after - 0.5 * before, 1e-6)))
    vals = np.array([r for r in rise if r is not None])
    if len(vals) < 2:
        return [DEFAULT_VELOCITY] * len(notes)
    lo, hi = np.percentile(vals, 5), np.percentile(vals, 95)
    span = max(hi - lo, 1e-6)
    out = []
    for r in rise:
        if r is None:
            out.append(DEFAULT_VELOCITY)
        else:
            out.append(int(np.clip(round(35 + (r - lo) / span * 75), 25, 120)))
    return out


def _tempo_seconds(mid):
    """Función ticks → segundos con el mapa de tempo de todo el archivo."""
    changes = sorted((t, m.tempo) for t, m in _abs_messages(mid) if m.type == "set_tempo")
    points = [(0, 0.0, 500000)]
    for tick, tempo in changes:
        t0, s0, tp = points[-1]
        points.append((tick, s0 + (tick - t0) * tp / 1e6 / mid.ticks_per_beat, tempo))

    def seconds(tick):
        t0, s0, tp = next(p for p in reversed(points) if p[0] <= tick)
        return s0 + (tick - t0) * tp / 1e6 / mid.ticks_per_beat
    return seconds


def _abs_messages(mid):
    for track in mid.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            yield tick, msg


def apply_velocities(midi_bytes, audio, sr):
    """Reescribe la velocity de cada note_on según el audio. Devuelve (bytes, nº notas)."""
    mid = mido.MidiFile(file=io.BytesIO(midi_bytes))
    sec = _tempo_seconds(mid)
    for track in mid.tracks:
        refs, notes = [], []
        tick = 0
        for i, msg in enumerate(track):
            tick += msg.time
            if msg.type == "note_on" and msg.velocity > 0:
                refs.append(i)
                notes.append((msg.note, sec(tick), msg.channel == 9))
        if not notes:
            continue
        for i, v in zip(refs, estimate_velocities(audio, sr, notes)):
            track[i] = track[i].copy(velocity=v)
    total = sum(1 for _, m in _abs_messages(mid) if m.type == "note_on" and m.velocity > 0)
    buf = io.BytesIO()
    mid.save(file=buf)
    return buf.getvalue(), total


# --- comandos ---------------------------------------------------------------------------
def _is_auth_error(e):
    name = type(e).__name__
    text = str(e).lower()
    return (name in ("GatedRepoError", "LocalTokenNotFoundError", "RepositoryNotFoundError")
            or "401" in text or "403" in text or "gated" in text or "token" in text and "hugging" in text)


SIZES = ("small", "medium", "large")
FALLBACK = {"small": ("small", "medium", "large"),
            "medium": ("medium", "large", "small"),
            "large": ("large", "medium", "small")}


def choose_model(requested, has_access):
    """El tamaño pedido si su licencia está aceptada; si no, el más parecido que sí lo esté."""
    for size in FALLBACK.get(requested, FALLBACK["medium"]):
        if has_access(size):
            return size
    return None


def _hf_access(size):
    from huggingface_hub import auth_check
    try:
        auth_check(REPO.format(size))
        return True
    except Exception:
        return False


def cmd_transcribe(wav, out, model_size="medium", piano_only=False):
    import soundfile as sf
    from muscriptor import TranscriptionModel
    from muscriptor.events import ProgressEvent
    from muscriptor.utils.midi import ExportOptions

    chosen = choose_model(model_size, _hf_access)
    if chosen is None:
        say(error="Hugging Face no da acceso a los pesos de Muscriptor: acepta la licencia "
                  "y pega tu token", kind="auth")
        return 3
    if chosen != model_size:
        say(detail=f"Usando el modelo {chosen}: es el que tiene la licencia aceptada")
    model_size = chosen

    say(stage=f"Cargando Muscriptor {model_size} (la 1.ª vez se descarga)", progress=0.0)
    try:
        model = TranscriptionModel.load_model(model_size)
    except Exception as e:
        if _is_auth_error(e):
            say(error="Hugging Face no da acceso a los pesos de Muscriptor: acepta la licencia "
                      "y pega tu token", kind="auth")
            return 3
        raise

    say(stage="Detectando tempo y compás", progress=0.0)
    grid = model.detect_beat_grid_for(wav)

    instruments = ["acoustic_piano"] if piano_only else None
    events = []
    for ev in model.transcribe(wav, instruments=instruments):
        if isinstance(ev, ProgressEvent):
            if ev.total:
                say(stage="Transcribiendo con Muscriptor", progress=ev.completed / ev.total,
                    detail=f"{ev.completed}/{ev.total} fragmentos de 5 s")
            continue
        events.append(ev)

    onsets = [e.start_time for e in events if hasattr(e, "instrument")]
    if grid is not None:
        grid = grid.with_onset_delay(onsets)
    midi = model.events_to_midi_bytes(iter(events), beat_grid=grid, export=ExportOptions())

    say(stage="Estimando la dinámica de cada nota", progress=1.0)
    audio, sr = sf.read(wav, dtype="float32", always_2d=True)
    midi, n = apply_velocities(midi, audio.mean(axis=1), sr)
    with open(out, "wb") as f:
        f.write(midi)
    say(stage="Listo", progress=1.0, detail=f"{n} notas")
    return 0


def cmd_login(token):
    from huggingface_hub import login

    login(token=token, add_to_git_credential=False)
    ok = [size for size in SIZES if _hf_access(size)]
    if not ok:
        print(f"Token guardado, pero falta aceptar la licencia en "
              f"https://huggingface.co/{REPO.format('medium')}", file=sys.stderr)
        return 4
    print("Acceso a Muscriptor confirmado (" + ", ".join(ok) + ")")
    return 0


def main(argv):
    if len(argv) >= 3 and argv[0] == "transcribe":
        model = argv[argv.index("--model") + 1] if "--model" in argv else "medium"
        return cmd_transcribe(argv[1], argv[2], model, "--piano-only" in argv)
    if len(argv) == 2 and argv[0] == "login":
        return cmd_login(argv[1])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as e:  # el error llega a Musamy como texto
        say(error=f"{type(e).__name__}: {e}"[:300])
        sys.exit(1)
