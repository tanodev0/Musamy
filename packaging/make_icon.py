"""Genera el icono de Musamy (1024x1024 PNG) con pygame."""
import os
import sys

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
import pygame  # noqa: E402

S = 1024
pygame.init()
icon = pygame.Surface((S, S), pygame.SRCALPHA)

# Fondo: cuadrado redondeado estilo macOS (márgenes de la plantilla de Apple)
m, r = 100, 185
body = pygame.Rect(m, m, S - 2 * m, S - 2 * m)
bg = pygame.Surface(body.size, pygame.SRCALPHA)
for y in range(body.h):                       # degradado vertical
    k = y / body.h
    col = (int(26 + 10 * k), int(24 + 6 * k), int(44 - 10 * k))
    pygame.draw.line(bg, col, (0, y), (body.w, y))
mask = pygame.Surface(body.size, pygame.SRCALPHA)
pygame.draw.rect(mask, (255, 255, 255, 255), mask.get_rect(), border_radius=r)
bg.blit(mask, (0, 0), special_flags=pygame.BLEND_RGBA_MIN)
icon.blit(bg, body.topleft)

# Teclado
kb_top = body.bottom - 250
n_white = 10
ww = (body.w - 120) / n_white
x0 = body.x + 60
keys_rect = pygame.Rect(x0, kb_top, ww * n_white, 190)
pygame.draw.rect(icon, (240, 240, 246), keys_rect, border_bottom_left_radius=36, border_bottom_right_radius=36)
for i in range(1, n_white):
    x = x0 + i * ww
    pygame.draw.line(icon, (175, 175, 190), (x, kb_top), (x, kb_top + 188), 4)
for i in (1, 2, 4, 5, 6, 8, 9):
    bx = x0 + i * ww - ww * 0.3
    pygame.draw.rect(icon, (22, 22, 30), (bx, kb_top, ww * 0.6, 112), border_bottom_left_radius=10,
                     border_bottom_right_radius=10)

# Notas cayendo (colores de la app)
palette = [(94, 186, 255), (255, 120, 120), (126, 224, 129), (255, 196, 87), (196, 140, 255)]
bars = [(1, 230, 200, 0), (3, 180, 300, 1), (4, 330, 160, 2), (6, 150, 250, 3), (8, 260, 220, 4),
        (2, 450, 110, 3), (7, 470, 140, 1)]
for key, top, h, c in bars:
    x = x0 + key * ww + ww * 0.12
    rect = pygame.Rect(x, body.y + top, ww * 0.76, h)
    rect.bottom = min(rect.bottom, kb_top - 18)
    pygame.draw.rect(icon, palette[c], rect, border_radius=18)
# La nota que está sonando ilumina su tecla
lit = pygame.Rect(x0 + 4 * ww + 4, kb_top + 2, ww - 8, 184)
pygame.draw.rect(icon, palette[2], lit, border_bottom_left_radius=8, border_bottom_right_radius=8)
pygame.draw.rect(icon, palette[2], (x0 + 4 * ww + ww * 0.12, kb_top - 150, ww * 0.76, 150), border_radius=18)
for i in (4, 5):                                # las negras quedan por encima de la tecla iluminada
    bx = x0 + i * ww - ww * 0.3
    pygame.draw.rect(icon, (22, 22, 30), (bx, kb_top, ww * 0.6, 112), border_bottom_left_radius=10,
                     border_bottom_right_radius=10)

out = sys.argv[1] if len(sys.argv) > 1 else "Musamy.png"
pygame.image.save(icon, out)
print(out)
