"""Dibujo del piano roll vertical y geometría para editar con el ratón."""
from __future__ import annotations

import bisect

import pygame

from keyboard import build_keys, is_black, note_name
from midi_parser import Note, Song

BG = (18, 19, 24)
LANE_BLACK = (24, 25, 32)
GRID_BEAT = (34, 36, 46)
GRID_BAR = (58, 61, 78)
OCTAVE_LINE = (40, 42, 54)
WHITE_KEY = (236, 236, 240)
BLACK_KEY = (26, 26, 30)
LIVE_COLOR = (255, 176, 64)
PALETTE = [
    (94, 186, 255), (255, 120, 120), (126, 224, 129), (255, 196, 87),
    (196, 140, 255), (255, 145, 210), (90, 220, 210), (240, 240, 140),
    (255, 160, 100), (150, 200, 255), (200, 230, 120), (230, 150, 255),
]
KEYBOARD_H = 120
EDGE = 6  # px del borde superior de una nota que sirven para cambiar su duración
BLACK_NOTE_COLOR = (21, 21, 176)   # notas de teclas negras: siempre este azul oscuro
LIVE_BLACK_SHADE = 0.42            # lo que tocas en teclas negras: naranja más oscuro


def shade(color, f):
    return tuple(max(0, min(255, int(c * f))) for c in color)


class Roll:
    def __init__(self, song: Song):
        self.song = song
        self.geo = None
        self.label_font = pygame.font.Font(None, 16)
        self.rebuild()

    def rebuild(self):
        """Recalcular índices tras cargar o editar."""
        notes = self.song.notes
        self.low = min([21] + [n.pitch for n in notes])
        self.high = max([108] + [n.pitch for n in notes])
        self.starts = [n.start for n in notes]
        self.max_len = max((n.end - n.start for n in notes), default=0.0)
        self.color_of = {k: PALETTE[i % len(PALETTE)] for i, k in enumerate(self.song.parts)}

    def part_color(self, key):
        return self.color_of.get(key, PALETTE[0])

    def note_color(self, n: Note):
        if is_black(n.pitch):
            return BLACK_NOTE_COLOR
        return shade(self.part_color(n.part), 0.78 + 0.22 * n.velocity / 127)  # la dinámica matiza

    def visible(self, t0, t1):
        parts = self.song.parts
        lo = bisect.bisect_left(self.starts, t0 - self.max_len)
        hi = bisect.bisect_right(self.starts, t1)
        for n in self.song.notes[lo:hi]:
            p = parts.get(n.part)
            if n.end >= t0 and (p is None or p.visible):
                yield n

    # --- geometría -----------------------------------------------------------------
    def set_view(self, width, roll_h, t, pps):
        self.geo = (build_keys(self.low, self.high, width), roll_h, t, pps)

    def note_rect(self, n: Note) -> pygame.Rect:
        keys, roll_h, t, pps = self.geo
        k = keys[n.pitch]
        y1 = roll_h - (n.start - t) * pps
        y0 = roll_h - (n.end - t) * pps
        h = max(3, y1 - y0)
        return pygame.Rect(round(k.x + 1), round(y1 - h), max(2, round(k.w - 2)), round(h))

    def time_at(self, y) -> float:
        _, roll_h, t, pps = self.geo
        return t + (roll_h - y) / pps

    def pitch_at(self, x) -> int:
        keys = self.geo[0]
        for k in keys.values():
            if k.black and k.x <= x < k.x + k.w:
                return k.pitch
        for k in keys.values():
            if not k.black and k.x <= x < k.x + k.w:
                return k.pitch
        return self.low if x < 0 else self.high

    def hit(self, x, y):
        """Nota bajo el punto (x, y) del área del roll, o None."""
        if not self.geo or y >= self.geo[1]:
            return None
        t = self.time_at(y)
        found = None
        for n in self.visible(t - 0.05, t + 0.05):
            if self.note_rect(n).inflate(0, 4).collidepoint(x, y):
                found = n  # la última dibujada queda encima
        return found

    # --- dibujo ------------------------------------------------------------------
    def draw(self, surf, t, pps, active=True, selected=None, live=(), live_pps=None):
        """t = instante en la línea del teclado. live = [(pitch, edad_inicio, edad_fin)]."""
        width = surf.get_width()
        roll_h = surf.get_height() - KEYBOARD_H
        self.set_view(width, roll_h, t, pps)
        keys = self.geo[0]
        t_top = t + roll_h / pps
        surf.fill(BG, (0, 0, width, roll_h))

        for k in keys.values():
            if k.black:
                surf.fill(LANE_BLACK, (k.x, 0, k.w, roll_h))
            elif k.pitch % 12 == 0:
                surf.fill(OCTAVE_LINE, (k.x, 0, 1, roll_h))

        for bt, bar in self.song.beats_between(t, t_top):
            y = roll_h - (bt - t) * pps
            surf.fill(GRID_BAR if bar else GRID_BEAT, (0, y, width, 1))

        sounding = {}
        for n in self.visible(t, t_top):
            rect = self.note_rect(n)
            col = self.note_color(n)
            pygame.draw.rect(surf, col, rect, border_radius=4)
            pygame.draw.rect(surf, shade(col, 0.6), rect, width=1, border_radius=4)
            if n is selected:
                pygame.draw.rect(surf, (255, 255, 255), rect.inflate(4, 4), width=2, border_radius=5)
            if active and n.start <= t < n.end:
                sounding[n.pitch] = col

        lp = live_pps or pps
        for pitch, age0, age1 in live:   # lo que tocas sube desde el teclado
            k = keys.get(pitch)
            if not k:
                continue
            y0, y1 = roll_h - age0 * lp, roll_h - age1 * lp
            if y1 < 0:
                continue
            rect = pygame.Rect(round(k.x + 1), round(y0), max(2, round(k.w - 2)), max(3, round(y1 - y0)))
            dark = LIVE_BLACK_SHADE if is_black(pitch) else 1.0
            pygame.draw.rect(surf, shade(LIVE_COLOR, 0.45 * dark), rect, border_radius=4)
            pygame.draw.rect(surf, shade(LIVE_COLOR, dark), rect, width=2, border_radius=4)
            if age1 == 0:
                sounding[pitch] = LIVE_COLOR

        self.draw_keyboard(surf, keys, roll_h, sounding)

    def draw_keyboard(self, surf, keys, y, sounding):
        surf.fill((10, 10, 12), (0, y, surf.get_width(), KEYBOARD_H))
        for k in keys.values():
            if not k.black:
                col = sounding.get(k.pitch, WHITE_KEY)
                pygame.draw.rect(surf, col, (round(k.x) + 1, y + 2, round(k.w) - 1, KEYBOARD_H - 4),
                                 border_bottom_left_radius=4, border_bottom_right_radius=4)
                if k.pitch % 12 == 0:
                    lbl = self.label_font.render(note_name(k.pitch), True, (110, 110, 120))
                    surf.blit(lbl, (k.x + (k.w - lbl.get_width()) / 2, y + KEYBOARD_H - 18))
        for k in keys.values():
            if k.black:
                col = sounding.get(k.pitch, BLACK_KEY)
                pygame.draw.rect(surf, col, (round(k.x), y + 2, round(k.w), KEYBOARD_H * 0.62),
                                 border_bottom_left_radius=3, border_bottom_right_radius=3)
        surf.fill(shade(PALETTE[0], 0.8), (0, y, surf.get_width(), 2))
