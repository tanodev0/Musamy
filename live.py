"""Entrada MIDI desde un piano/teclado y grabación de lo que se toca."""
from __future__ import annotations

import mido

from midi_parser import Control, Note

MIN_LEN = 0.01
SUSTAIN = 64


class DualChannelFilter:
    """Descarta la copia de un mensaje que llega a la vez por otro canal.

    Algunos pianos (p. ej. Yamaha Clavinova CLP-820) envían cada nota y cada
    pedal por dos canales; sin esto todo suena y se graba doble."""

    WINDOW = 0.015  # segundos

    def __init__(self):
        self.recent: dict[tuple, tuple[float, int]] = {}

    @staticmethod
    def _key(msg):
        if msg.type in ("note_on", "note_off"):
            on = msg.type == "note_on" and msg.velocity > 0
            return ("on" if on else "off", msg.note)
        if msg.type == "control_change":
            return ("cc", msg.control, msg.value)
        if msg.type == "pitchwheel":
            return ("pitch", msg.pitch)
        return None

    def accept(self, msg, now: float) -> bool:
        key = self._key(msg)
        if key is None:
            return True
        prev = self.recent.get(key)
        if prev and prev[1] != msg.channel and now - prev[0] < self.WINDOW:
            return False
        self.recent[key] = (now, msg.channel)
        return True


class Recorder:
    """Graba lo que se toca. El pedal de sustain se convierte en duración de nota,
    así lo que ves y editas dura lo mismo que lo que suena."""

    def __init__(self):
        self.active = False
        self.pedal = False
        self._open: dict[int, tuple[float, int]] = {}        # teclas pulsadas
        self._held: dict[int, tuple[float, int]] = {}        # soltadas, sostenidas por el pedal
        self._notes: list[tuple[int, float, float, int]] = []
        self._controls: list[tuple[float, str, int, int]] = []

    def start(self):
        pedal = self.pedal            # el pedal puede estar ya pisado al empezar
        self.__init__()
        self.pedal = pedal
        self.active = True

    def _close(self, pitch, start, vel, t):
        self._notes.append((pitch, start, max(t, start + MIN_LEN), vel))

    def note_on(self, t, pitch, vel):
        if not self.active:
            return
        if vel == 0:
            return self.note_off(t, pitch)
        if pitch in self._held:            # vuelves a tocarla con el pedal pisado
            self._close(pitch, *self._held.pop(pitch), t)
        if pitch in self._open:            # la misma tecla otra vez sin soltar
            self.note_off(t, pitch)
        self._open[pitch] = (max(0.0, t), vel)

    def note_off(self, t, pitch):
        if not (self.active and pitch in self._open):
            return
        start, vel = self._open.pop(pitch)
        if self.pedal:
            self._held[pitch] = (start, vel)
        else:
            self._close(pitch, start, vel, t)

    def control(self, t, kind, a, b=0):
        if kind == "cc" and a == SUSTAIN:
            down = b >= 64
            if self.pedal and not down:    # pedal arriba: terminan las sostenidas
                for pitch, (start, vel) in list(self._held.items()):
                    self._close(pitch, start, vel, t)
                self._held.clear()
            self.pedal = down
            return
        if self.active:
            self._controls.append((max(0.0, t), kind, a, b))

    def stop(self, t, track, channel):
        for pitch in list(self._open):
            start, vel = self._open.pop(pitch)
            self._close(pitch, start, vel, t)
        for pitch, (start, vel) in self._held.items():
            self._close(pitch, start, vel, t)
        self._held.clear()
        self.active = False
        notes = sorted((Note(p, s, e, v, channel, track) for p, s, e, v in self._notes),
                       key=lambda n: (n.start, n.pitch))
        controls = [Control(tt, track, channel, k, a, b) for tt, k, a, b in self._controls]
        return notes, controls


class MidiInput:
    """Abre un puerto MIDI de entrada; `callback(msg)` se llama desde otro hilo."""

    def __init__(self, callback):
        self.callback = callback
        self.port = None
        self.name: str | None = None

    @staticmethod
    def available() -> list[str]:
        try:
            return list(dict.fromkeys(mido.get_input_names()))
        except Exception:
            return []

    def open(self, name: str):
        self.close()
        self.port = mido.open_input(name, callback=self.callback)
        self.name = name

    def close(self):
        if self.port:
            self.port.close()
        self.port = None
        self.name = None
