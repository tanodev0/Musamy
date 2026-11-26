"""Modelo de la canción: lee y guarda .mid con tiempos en segundos."""
from __future__ import annotations

import bisect
from collections import defaultdict
from dataclasses import dataclass, field

import mido

from gm import instrument_name

DEFAULT_TEMPO = 500_000  # microsegundos por negra (120 bpm)
DRUM_CHANNEL = 9


@dataclass(frozen=True)
class Note:
    pitch: int
    start: float
    end: float
    velocity: int
    channel: int
    track: int

    @property
    def part(self):
        return (self.track, self.channel)


@dataclass(frozen=True)
class Control:
    """kind 'cc': a=controlador, b=valor.  kind 'pitch': a=-8192..8191."""
    time: float
    track: int
    channel: int
    kind: str
    a: int
    b: int = 0

    @property
    def part(self):
        return (self.track, self.channel)


@dataclass
class Part:
    """Un instrumento: las notas de un canal dentro de una pista."""
    track: int
    channel: int
    name: str
    program: int = 0
    visible: bool = True

    @property
    def key(self):
        return (self.track, self.channel)

    @property
    def drum(self):
        return self.channel == DRUM_CHANNEL

    @property
    def instrument(self):
        return instrument_name(self.program, self.drum)


class TempoMap:
    """Convierte ticks absolutos <-> segundos teniendo en cuenta los cambios de tempo."""

    def __init__(self, ticks_per_beat: int, tempo_changes: list[tuple[int, int]]):
        self.tpb = ticks_per_beat
        self.ticks_ = [0]
        self.secs = [0.0]
        self.tempos = [DEFAULT_TEMPO]
        for tick, tempo in sorted(tempo_changes):
            if tick == self.ticks_[-1]:
                self.tempos[-1] = tempo
                continue
            self.secs.append(self.seconds(tick))
            self.ticks_.append(tick)
            self.tempos.append(tempo)

    def _spt(self, i):  # segundos por tick en el tramo i
        return self.tempos[i] / 1e6 / self.tpb

    def seconds(self, tick: float) -> float:
        i = max(0, bisect.bisect_right(self.ticks_, tick) - 1)
        return self.secs[i] + (tick - self.ticks_[i]) * self._spt(i)

    def ticks(self, sec: float) -> float:
        i = max(0, bisect.bisect_right(self.secs, sec) - 1)
        return self.ticks_[i] + (sec - self.secs[i]) / self._spt(i)

    def changes(self):
        return list(zip(self.ticks_, self.tempos))


@dataclass
class Song:
    notes: list[Note]
    controls: list[Control]
    parts: dict[tuple[int, int], Part]
    tempo: TempoMap
    beats_per_bar: int = 4
    duration: float = 0.0
    path: str | None = None
    extra: dict = field(default_factory=dict)

    def refresh(self):
        self.notes.sort(key=lambda n: (n.start, n.pitch))
        self.controls.sort(key=lambda c: c.time)
        self.duration = max((n.end for n in self.notes), default=0.0)

    def beats_between(self, t0: float, t1: float) -> list[tuple[float, bool]]:
        """Pulsos en [t0, t1] como (segundos, es_inicio_de_compás)."""
        tpb = self.tempo.tpb
        k = max(0, int(self.tempo.ticks(max(0.0, t0)) // tpb))
        out = []
        while True:
            t = self.tempo.seconds(k * tpb)
            if t > t1:
                return out
            if t >= t0 - 1e-9:
                out.append((t, k % self.beats_per_bar == 0))
            k += 1

    def free_channel(self) -> int:
        used = {p.channel for p in self.parts.values()}
        for ch in list(range(9)) + list(range(10, 16)):
            if ch not in used:
                return ch
        return 0


def empty_song() -> Song:
    return Song([], [], {}, TempoMap(480, []))


def load_midi(path: str) -> Song:
    mid = mido.MidiFile(path, clip=True)

    tempo_changes: list[tuple[int, int]] = []
    beats_per_bar = None
    first_program: dict[int, int] = {}          # canal -> programa (en cualquier pista)
    for track in mid.tracks:
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "set_tempo":
                tempo_changes.append((tick, msg.tempo))
            elif msg.type == "time_signature" and beats_per_bar is None:
                beats_per_bar = msg.numerator
            elif msg.type == "program_change":
                first_program.setdefault(msg.channel, msg.program)
    tmap = TempoMap(mid.ticks_per_beat, tempo_changes)

    notes: list[Note] = []
    controls: list[Control] = []
    parts: dict[tuple[int, int], Part] = {}
    for ti, track in enumerate(mid.tracks):
        tname = track.name.strip()
        programs: dict[int, int] = {}
        pending: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        track_controls = []
        tick = 0
        for msg in track:
            tick += msg.time
            if msg.type == "program_change":
                programs.setdefault(msg.channel, msg.program)
            elif msg.type == "note_on" and msg.velocity > 0:
                pending[(msg.channel, msg.note)].append((tick, msg.velocity))
            elif msg.type in ("note_off", "note_on"):
                stack = pending.get((msg.channel, msg.note))
                if stack:
                    start, vel = stack.pop(0)
                    notes.append(Note(msg.note, tmap.seconds(start), tmap.seconds(tick),
                                      vel, msg.channel, ti))
            elif msg.type == "control_change":
                track_controls.append(Control(tmap.seconds(tick), ti, msg.channel, "cc",
                                              msg.control, msg.value))
            elif msg.type == "pitchwheel":
                track_controls.append(Control(tmap.seconds(tick), ti, msg.channel, "pitch",
                                              msg.pitch))
        for (ch, pitch), stack in pending.items():   # notas nunca apagadas
            for start, vel in stack:
                notes.append(Note(pitch, tmap.seconds(start), tmap.seconds(tick), vel, ch, ti))

        channels = sorted({n.channel for n in notes if n.track == ti})
        for ch in channels:
            prog = programs.get(ch, first_program.get(ch, 0))
            part = Part(ti, ch, "", prog)
            base = tname or part.instrument
            part.name = base if len(channels) == 1 else f"{base} · canal {ch + 1}"
            parts[part.key] = part
        controls += track_controls

    # Controles en pistas/canales sin notas: se asignan al instrumento de ese canal (o se descartan).
    fixed = []
    for c in controls:
        if c.part not in parts:
            owner = next((p for p in parts.values() if p.channel == c.channel), None)
            if owner is None:
                continue
            c = Control(c.time, owner.track, owner.channel, c.kind, c.a, c.b)
        fixed.append(c)

    song = Song(notes, fixed, dict(sorted(parts.items())), tmap, beats_per_bar or 4, path=path)
    song.refresh()
    return song


def save_midi(song: Song, path: str) -> None:
    tm = song.tempo
    mid = mido.MidiFile(ticks_per_beat=tm.tpb, type=1)

    def track_from(events, name=None):
        tr = mido.MidiTrack()
        if name:
            tr.append(mido.MetaMessage("track_name", name=name, time=0))
        last = 0
        for tick, _, msg in sorted(events, key=lambda e: (e[0], e[1])):
            tr.append(msg.copy(time=tick - last))
            last = tick
        mid.tracks.append(tr)

    conductor = [(t, 0, mido.MetaMessage("set_tempo", tempo=tempo)) for t, tempo in tm.changes()]
    conductor.append((0, 0, mido.MetaMessage("time_signature", numerator=song.beats_per_bar,
                                             denominator=4)))
    track_from(conductor)

    tick = lambda s: max(0, round(tm.ticks(s)))
    for part in song.parts.values():
        ch = part.channel
        ev = []
        if not part.drum:
            ev.append((0, 0, mido.Message("program_change", channel=ch, program=part.program)))
        for c in song.controls:
            if c.part == part.key:
                msg = (mido.Message("control_change", channel=ch, control=c.a, value=c.b)
                       if c.kind == "cc" else mido.Message("pitchwheel", channel=ch, pitch=c.a))
                ev.append((tick(c.time), 1, msg))
        for n in song.notes:
            if n.part == part.key:
                ev.append((tick(n.start), 2, mido.Message("note_on", channel=ch, note=n.pitch,
                                                          velocity=n.velocity)))
                ev.append((max(tick(n.end), tick(n.start) + 1), 0,
                           mido.Message("note_off", channel=ch, note=n.pitch)))
        track_from(ev, part.name)
    mid.save(path)
