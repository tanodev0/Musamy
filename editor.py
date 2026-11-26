"""Operaciones de edición de notas con deshacer."""
from __future__ import annotations

from dataclasses import replace

from midi_parser import Note, Part, Song

MIN_LEN = 0.03
MAX_UNDO = 200


class Editor:
    def __init__(self, song: Song):
        self.song = song
        self.history: list[tuple] = []

    def set_song(self, song: Song):
        self.song = song
        self.history = []

    # --- deshacer ----------------------------------------------------------------
    def begin(self):
        """Guarda el estado actual antes de un cambio."""
        s = self.song
        self.history.append((list(s.notes), list(s.controls), dict(s.parts)))
        del self.history[:-MAX_UNDO]

    def discard(self):
        """Descarta el último begin() si al final no hubo cambio."""
        if self.history:
            self.history.pop()

    def undo(self) -> bool:
        if not self.history:
            return False
        s = self.song
        s.notes, s.controls, s.parts = self.history.pop()
        s.refresh()
        return True

    # --- cambios -----------------------------------------------------------------
    def _swap(self, old: Note, new: Note) -> Note:
        notes = self.song.notes
        i = next(i for i, n in enumerate(notes) if n is old)
        notes[i] = new
        self.song.refresh()
        return new

    def move(self, note: Note, start: float, pitch: int) -> Note:
        start = max(0.0, start)
        pitch = max(0, min(127, pitch))
        return self._swap(note, replace(note, start=start, end=start + note.end - note.start,
                                        pitch=pitch))

    def resize(self, note: Note, end: float) -> Note:
        return self._swap(note, replace(note, end=max(note.start + MIN_LEN, end)))

    def add(self, part: Part, pitch: int, start: float, length: float, velocity=100) -> Note:
        n = Note(pitch, max(0.0, start), max(0.0, start) + max(MIN_LEN, length), velocity,
                 part.channel, part.track)
        self.song.notes.append(n)
        self.song.refresh()
        return n

    def delete(self, note: Note):
        self.song.notes = [n for n in self.song.notes if n is not note]
        self.song.refresh()

    # --- rejilla -----------------------------------------------------------------
    def snap(self, t: float, div: int) -> float:
        """Ajusta t a la rejilla de 1/div de pulso (div=0: sin ajuste)."""
        if not div:
            return t
        tm = self.song.tempo
        step = tm.tpb / div
        return tm.seconds(round(tm.ticks(max(0.0, t)) / step) * step)

    def beat_length(self, t: float) -> float:
        tm = self.song.tempo
        return tm.seconds(tm.ticks(max(0.0, t)) + tm.tpb) - max(0.0, t)
