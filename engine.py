"""Sonido en tiempo real (FluidSynth) y reproductor que envía cada nota a su hora."""
from __future__ import annotations

import bisect
import glob
import os
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SF2_DIRS = [
    os.path.join(HERE, "soundfonts"),
    os.path.expanduser("~/Library/Audio/Sounds/Banks"),
    "/opt/homebrew/share/soundfonts",
    "/usr/share/sounds/sf2",
    "/usr/share/soundfonts",
]
LIVE_CHANNEL = 15                                   # canal del piano conectado
PLAY_CHANNELS = [c for c in range(15) if c != 9]    # canales para la canción (9 = batería)


def find_soundfont() -> str | None:
    env = os.environ.get("PIANOROLL_SF2")
    if env and os.path.isfile(env):
        return env
    for d in SF2_DIRS:
        found = sorted(glob.glob(os.path.join(d, "*.sf2")) + glob.glob(os.path.join(d, "*.sf3")))
        if found:
            return found[0]
    return None


class FluidSynth:
    def __init__(self, soundfont: str, gain: float = 0.5):
        import fluidsynth  # requiere la librería del sistema (brew install fluid-synth)

        # period-size < 256 deja atascado el driver CoreAudio (no suena nada).
        # 256 x 2 ≈ 12 ms de latencia: suficiente para tocar en vivo.
        self.fs = fluidsynth.Synth(gain=gain, samplerate=44100.0, **{
            "audio.period-size": 256, "audio.periods": 2, "synth.polyphony": 512})
        driver = {"darwin": "coreaudio", "win32": "dsound"}.get(sys.platform)
        self.fs.start(driver=driver)
        self.sfid = self.fs.sfload(soundfont)
        if self.sfid < 0:
            raise RuntimeError(f"No se pudo cargar {soundfont}")
        self.name = os.path.basename(soundfont)
        for ch in range(16):
            self.program(ch, 0, ch == 9)

    def program(self, ch, program, drum=False):
        self.fs.program_select(ch, self.sfid, 128 if drum else 0, 0 if drum else program)

    def noteon(self, ch, pitch, vel):
        self.fs.noteon(ch, pitch, vel)

    def noteoff(self, ch, pitch):
        self.fs.noteoff(ch, pitch)

    def cc(self, ch, ctrl, value):
        self.fs.cc(ch, ctrl, value)

    def pitch(self, ch, value):
        self.fs.pitch_bend(ch, value)

    def all_off(self, ch):
        self.fs.cc(ch, 64, 0)        # suelta el pedal
        self.fs.all_sounds_off(ch)
        self.fs.pitch_bend(ch, 0)

    def close(self):
        self.fs.delete()


class NullSynth:
    """Sin audio: la app sigue funcionando en silencio."""
    name = None

    def __getattr__(self, _):
        return lambda *a, **k: None


def make_synth():
    sf2 = find_soundfont()
    if not sf2:
        return NullSynth(), "No hay soundfont (.sf2) en soundfonts/: sin sonido"
    try:
        return FluidSynth(sf2), None
    except Exception as e:
        return NullSynth(), f"FluidSynth no disponible ({e}): sin sonido"


class Player:
    """Reloj de la canción + planificador de eventos hacia el sintetizador."""

    def __init__(self, synth, threaded: bool = True):
        self.synth = synth
        self.lock = threading.RLock()
        self.song = None
        self.events: list[tuple] = []
        self.times: list[float] = []
        self.idx = 0
        self.channel_of: dict[tuple[int, int], int] = {}
        self.hidden: set[tuple[int, int]] = set()
        self.playing = False
        self.speed = 1.0
        self.t0 = 0.0
        self.w0 = time.perf_counter()
        self._alive = threaded
        if threaded:
            threading.Thread(target=self._loop, daemon=True).start()

    # --- reloj ---------------------------------------------------------------
    def now(self) -> float:
        if self.playing:
            return self.t0 + (time.perf_counter() - self.w0) * self.speed
        return self.t0

    def _rebase(self, t):
        self.t0 = t
        self.w0 = time.perf_counter()

    # --- canción -------------------------------------------------------------
    def load(self, song):
        with self.lock:
            self.song = song
            self.channel_of = {}
            i = 0
            for key, part in song.parts.items():
                if part.drum:
                    ch = 9
                else:
                    ch = PLAY_CHANNELS[i % len(PLAY_CHANNELS)]
                    i += 1
                self.channel_of[key] = ch
                self.synth.program(ch, part.program, part.drum)
            self.hidden = {k for k, p in song.parts.items() if not p.visible}
            ev = []
            for n in song.notes:
                ev.append((n.start, 2, "on", n.part, n.pitch, n.velocity))
                ev.append((n.end, 0, "off", n.part, n.pitch, 0))
            for c in song.controls:
                ev.append((c.time, 1, c.kind, c.part, c.a, c.b))
            ev.sort(key=lambda e: (e[0], e[1]))
            self.events = ev
            self.times = [e[0] for e in ev]
            self.idx = bisect.bisect_left(self.times, self.now())

    def advance(self, t):
        ev = self.events
        while self.idx < len(ev) and ev[self.idx][0] <= t:
            _, _, kind, key, a, b = ev[self.idx]
            self.idx += 1
            ch = self.channel_of.get(key)
            if ch is None:
                continue
            if kind == "on":
                if key not in self.hidden:
                    self.synth.noteon(ch, a, b)
            elif kind == "off":
                if key not in self.hidden:
                    self.synth.noteoff(ch, a)
            elif kind == "cc":
                self.synth.cc(ch, a, b)
            elif kind == "pitch":
                self.synth.pitch(ch, a)

    def _silence(self):
        for ch in set(self.channel_of.values()):
            self.synth.all_off(ch)

    def _chase(self, t):
        """Restaura pedal/volumen/etc. vigentes en t (al saltar o reanudar)."""
        last = {}
        for c in self.song.controls if self.song else ():
            if c.time >= t:
                break
            ch = self.channel_of.get(c.part)
            if ch is not None:
                last[(ch, c.kind, c.a if c.kind == "cc" else 0)] = c
        for (ch, kind, _), c in last.items():
            if kind == "cc":
                self.synth.cc(ch, c.a, c.b)
            else:
                self.synth.pitch(ch, c.a)

    # --- transporte ----------------------------------------------------------
    def play(self):
        with self.lock:
            if not self.playing:
                self._chase(self.t0)
                self._rebase(self.t0)
                self.playing = True

    def pause(self):
        with self.lock:
            if self.playing:
                self._rebase(self.now())
                self.playing = False
                self._silence()

    def seek(self, t):
        with self.lock:
            self._rebase(t)
            self._silence()
            self.idx = bisect.bisect_left(self.times, t)
            self._chase(t)

    def set_speed(self, speed):
        with self.lock:
            self._rebase(self.now())
            self.speed = speed

    # --- instrumentos ----------------------------------------------------------
    def set_visible(self, key, visible):
        with self.lock:
            self.song.parts[key].visible = visible
            if visible:
                self.hidden.discard(key)
            else:
                self.hidden.add(key)
                self.synth.all_off(self.channel_of[key])

    def set_program(self, key, program):
        with self.lock:
            part = self.song.parts[key]
            part.program = program
            self.synth.program(self.channel_of[key], program, part.drum)

    # --- hilo ------------------------------------------------------------------
    def _loop(self):
        while self._alive:
            with self.lock:
                if self.playing:
                    self.advance(self.now())
            time.sleep(0.001)

    def close(self):
        self._alive = False
        with self.lock:
            self.playing = False
            self._silence()
