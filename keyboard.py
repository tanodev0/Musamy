"""Geometría del teclado: dónde cae cada tecla en el eje horizontal."""
from __future__ import annotations

from dataclasses import dataclass

BLACK_PCS = {1, 3, 6, 8, 10}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


@dataclass(frozen=True)
class Key:
    pitch: int
    x: float
    w: float
    black: bool


def is_black(pitch: int) -> bool:
    return pitch % 12 in BLACK_PCS


def note_name(pitch: int) -> str:
    return f"{NAMES[pitch % 12]}{pitch // 12 - 1}"  # 60 -> C4


def build_keys(low: int, high: int, width: float) -> dict[int, Key]:
    """Reparte las teclas blancas en `width` px; las negras se centran en la frontera."""
    if is_black(low):
        low -= 1
    if is_black(high):
        high += 1
    n_white = sum(1 for p in range(low, high + 1) if not is_black(p))
    ww = width / n_white
    bw = ww * 0.6
    keys: dict[int, Key] = {}
    wi = 0
    for p in range(low, high + 1):
        if is_black(p):
            keys[p] = Key(p, wi * ww - bw / 2, bw, True)
        else:
            keys[p] = Key(p, wi * ww, ww, False)
            wi += 1
    return keys
