#!/usr/bin/env python3
"""Иконки приложения доски (PNG) из того же рисунка, что фавикон: «>_» на синем. Только стандартная библиотека.
any — скруглённый квадрат; maskable — заливка до краёв, значок в безопасной зоне (круг 80%), Android сам обрежет форму.
Запуск: python3 scripts/make-icons.py  → ui/icon-{192,512}.png, ui/icon-maskable-{192,512}.png"""
import os, struct, zlib

BG, FG = (0x3B, 0x5B, 0xDB), (0xFF, 0xFF, 0xFF)
# Рисунок в координатах 32×32, как фавикон: галочка (ломаная толщиной 3) и черта (капсула)
STROKES = [((8, 11), (14, 16), 1.5), ((14, 16), (8, 21), 1.5), ((17.5, 20.5), (23.5, 20.5), 1.5)]
CENTER = (15.75, 16)  # середина рисунка


def seg_dist(px, py, a, b):
    ax, ay = a; bx, by = b
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return ((px - ax - t * dx) ** 2 + (py - ay - t * dy) ** 2) ** 0.5


def inside_rounded(px, py, size, r):
    cx, cy = min(max(px, r), size - r), min(max(py, r), size - r)
    return (px - cx) ** 2 + (py - cy) ** 2 <= r * r


def render(size, maskable, ss=4):
    scale = size / 32 * (0.72 if maskable else 1.0)
    off = (size / 2 - CENTER[0] * scale, size / 2 - CENTER[1] * scale) if maskable else (0, 0)
    radius = size * 0.22
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            bg = fg = 0
            for sy in range(ss):
                for sx in range(ss):
                    px, py = x + (sx + .5) / ss, y + (sy + .5) / ss
                    if not maskable and not inside_rounded(px, py, size, radius):
                        continue
                    bg += 1
                    gx, gy = (px - off[0]) / scale, (py - off[1]) / scale
                    if any(seg_dist(gx, gy, a, b) <= w for a, b, w in STROKES):
                        fg += 1
            n = ss * ss
            alpha = bg / n
            mix = fg / bg if bg else 0
            row += bytes(round(BG[i] * (1 - mix) + FG[i] * mix) for i in range(3)) + bytes([round(alpha * 255)])
        rows.append(bytes(row))

    def chunk(t, d):
        return struct.pack('>I', len(d)) + t + d + struct.pack('>I', zlib.crc32(t + d))
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', size, size, 8, 6, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b''.join(rows), 9)) + chunk(b'IEND', b''))


if __name__ == '__main__':
    ui = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'ui')
    for size in (192, 512):
        for maskable in (False, True):
            name = f"icon-{'maskable-' if maskable else ''}{size}.png"
            with open(os.path.join(ui, name), 'wb') as f:
                f.write(render(size, maskable))
            print(name)
