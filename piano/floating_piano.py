"""Borderless, per-pixel-alpha 88-key piano that never takes FreePiano's focus.

Same shell as floating_keyboard.FloatingKeyboard: the Tk thread owns a native
layered window, Pillow rasterizes at 2x, and UpdateLayeredWindow presents
premultiplied BGRA. Keys are transparent with white outlines; a note that is
currently sounding fills with COLOR, so the window doubles as a note display.
"""
from __future__ import annotations

import ctypes as C
import math
import os
import random
import time
from ctypes import wintypes as W
from pathlib import Path

from .floating_keyboard import (BLEND, BITMAPINFO, COLOR, POINT, SIZE, LayeredSurface,
                                clean_settings, desktop_bounds, desktop_layout,
                                fit_position, recover_position)

LOW, HIGH = 21, 108                      # A0..C8
BLACK_PITCH = {1, 3, 6, 8, 10}
NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
BASE_WIDTH = 1500
RATIO = 262 / 1800                       # 高宽比，来自设计样板
OUTLINE_W, OUTLINE_B = 205, 235          # 白键 / 黑键描边亮度
FRAME_INTERVAL = 1 / 60
LINE_W, KEY_LINE_W = 1.2, 2.0            # 分隔线 / 黑键描边粗细


def note_name(midi: int) -> str:
    return f"{NAMES[midi % 12]}{midi // 12 - 1}"


class FloatingPiano:
    def __init__(self, root, settings=None, on_change=lambda: None, on_visibility=lambda visible: None):
        if os.name != "nt":
            raise RuntimeError("透明悬浮钢琴需要 Windows。")
        from PIL import Image, ImageDraw, ImageFont, ImageFilter
        self.Image, self.Draw, self.Font, self.Filter = Image, ImageDraw, ImageFont, ImageFilter
        self.root, self.on_change, self.on_visibility = root, on_change, on_visibility
        self.settings = clean_settings(settings)
        self.active = set()
        self.trails = []
        self.visible = self.disposed = self.hover = self.panel = False
        self.gesture = None
        self.dirty = True
        self._timer = self._save_timer = None
        self._next_frame = None
        self._fonts = {}
        self.hits, self.sliders = {}, {}
        self.last_inside = 0
        self.work_areas, self.primary_area = desktop_layout()
        self.desktop = desktop_bounds(self.work_areas)
        self._layout_dirty = False
        self.width = self._clamp_width(BASE_WIDTH * self.settings["scale"] / 100)
        self.height = self._height()
        left, top, right, bottom = self.primary_area
        saved = isinstance(settings, dict) and "x" in settings and "y" in settings and (self.settings["x"], self.settings["y"]) != (-1, -1)
        self.x = int(self.settings["x"] if saved else (left + right - self.width) / 2)
        self.y = int(self.settings["y"] if saved else bottom - self.height - 60)
        self._clamp_position()
        self.x, self.y = recover_position(self.x, self.y, self.width, self.height, self.work_areas)
        self.surface = LayeredSurface(self._dispatch, "✨ 悬浮钢琴")
        self.effects = LayeredSurface(self._effects_dispatch, "✨ 悬浮钢琴光轨")
        self._empty_effects = self.Image.new("RGBA", (1, 1))
        self.effects.user.GetWindowLongW.argtypes = [W.HWND, C.c_int]
        self.effects.user.GetWindowLongW.restype = C.c_long
        self.effects.user.SetWindowLongW.argtypes = [W.HWND, C.c_int, C.c_long]
        self.effects.user.SetWindowLongW.restype = C.c_long
        style = self.effects.user.GetWindowLongW(self.effects.hwnd, -20)
        self.effects.user.SetWindowLongW(self.effects.hwnd, -20, style | 0x20)

    # ---------- geometry ----------
    def _clamp_width(self, width):
        maximum = min(1800, max(min(r - l - 24, (b - t - 96) / RATIO) for l, t, r, b in self.work_areas))
        return int(max(600, min(maximum, round(width))))

    def _height(self):
        return max(110, round(self.width * RATIO))

    def _clamp_position(self):
        self.x, self.y = fit_position(self.x, self.y, self.width, self.height, self.desktop)

    def _refresh_desktop(self):
        self.work_areas, self.primary_area = desktop_layout()
        self.desktop = desktop_bounds(self.work_areas)
        self._clamp_position()
        self.x, self.y = recover_position(self.x, self.y, self.width, self.height, self.work_areas)
        self._layout_dirty, self.dirty = False, True

    def host_area(self):
        """窗口覆盖面积最大的那块屏幕；全部不可见时退回主屏。"""
        def overlap(area):
            return max(0, min(self.x + self.width, area[2]) - max(self.x, area[0]))
        best = max(self.work_areas, key=overlap, default=None)
        return best if best and overlap(best) > 0 else self.primary_area

    def center(self):
        """水平居中到窗口所在的那块屏幕，纵向保持手动位置。"""
        left, _, right, _ = self.host_area()
        self.x = round(left + (right - left - self.width) / 2) if self.width <= right - left else round(left)
        self._clamp_position()
        if self.visible:
            self.surface.user.SetWindowPos(self.surface.hwnd, None, self.x, self.y, 0, 0, 0x15)
        self.dirty = True
        self._changed()

    def export_settings(self):
        return dict(self.settings, scale=round(self.width / BASE_WIDTH * 100, 1), x=self.x, y=self.y)

    # ---------- persistence ----------
    def _changed(self):
        if self._save_timer:
            self.root.after_cancel(self._save_timer)
        self._save_timer = self.root.after(350, self._persist)

    def _persist(self):
        self._save_timer = None
        self.on_change()

    # ---------- state ----------
    def set_active(self, midis=()):
        active = {int(m) for m in midis if LOW <= int(m) <= HIGH}
        if active != self.active:
            now = time.monotonic()
            for midi in active - self.active:
                if self.visible:
                    self.trails.append([midi, now, None])
            for trail in self.trails:
                if trail[0] not in active and trail[2] is None:
                    trail[2] = now
            self.active = active
            self.dirty = True

    def _effects_dispatch(self, hwnd, message, wparam, lparam):
        if message == 0x84:  # HTTRANSPARENT
            return -1
        if message == 0x21:
            return 3
        return self._native_user.DefWindowProcW(hwnd, message, wparam, lparam)

    def _paint_effects(self, now):
        from PIL import ImageChops
        if not self.trails:
            self.effects.present(self._empty_effects, self.x, self.y)
            return
        whites, blacks, unit, _, top, key_h, _ = self._keys()
        height = round(key_h * 3)
        image = self.Image.new("RGBA", (self.width, height), (0, 0, 0, 0))
        origin = height
        speed = height / 1.7
        surviving = []
        for midi, start, end in sorted(self.trails, key=lambda trail: trail[0] in blacks):
            age = now - start
            tail = (now - (end if end is not None else now)) * speed
            if tail >= height:
                continue
            surviving.append([midi, start, end])
            key = blacks.get(midi) or whites.get(midi)
            if not key:
                continue
            x, width = key[:2]
            head = min(height, age * speed)
            y1, y2 = max(0, origin - head), min(height, origin - tail)
            if y2 > y1:
                sprite, cap = self._glow_sprite(width, midi in blacks)
                length = max(1, round(y2-y1))
                # Keep the soft ends fixed while stretching only the middle.
                if length <= cap * 2:
                    bar = sprite.resize((sprite.width, length), self.Image.Resampling.BILINEAR)
                else:
                    bar = self.Image.new("RGBA", (sprite.width, length))
                    bar.paste(sprite.crop((0, 0, sprite.width, cap)), (0, 0))
                    middle = sprite.crop((0, cap, sprite.width, sprite.height-cap))
                    bar.paste(middle.resize((sprite.width, length-cap*2), self.Image.Resampling.NEAREST), (0, cap))
                    bar.paste(sprite.crop((0, sprite.height-cap, sprite.width, sprite.height)), (0, length-cap))
                image.alpha_composite(bar, (round(x + width/2 - sprite.width/2), round(y1)))
            if age < .22:
                spark = self._impact_sprite(unit)
                spark = spark.copy()
                spark.putalpha(spark.getchannel("A").point(lambda a: round(a * (1-age/.22))))
                image.alpha_composite(spark, (round(x + width/2 - spark.width/2), height - spark.height//2))
            if age < .7:
                draw = self.Draw.Draw(image)
                rng = random.Random(midi * 65537 + int(start * 1000))
                for _ in range(16):
                    vx = (rng.random() - .5) * unit * 3
                    vy = -(0.7 + rng.random() * 2.3) * unit
                    life = .3 + rng.random() * .4
                    radius = max(1, round(unit * (.018 + rng.random() * .025)))
                    if age < life:
                        px = x + width/2 + vx * age
                        py = height + vy * age + unit * 1.5 * age * age
                        alpha = round(225 * (1-age/life))
                        draw.ellipse((px-radius, py-radius, px+radius, py+radius), fill=(255, 236, 242, alpha))
        self.trails = surviving
        bounds = image.getbbox()
        if bounds is None:
            self.effects.present(self._empty_effects, self.x, self.y)
            return
        left, upper, right, lower = bounds
        image = image.crop(bounds)
        fade_height = max(1, round(height * .3))
        if upper < fade_height:
            if getattr(self, "_fade_height", None) != fade_height:
                gradient = self.Image.linear_gradient("L").resize((1, fade_height))
                self._fade_gradient, self._fade_height = gradient, fade_height
            rows = min(fade_height, lower) - upper
            gradient = self._fade_gradient.crop((0, upper, 1, upper + rows))
            band = image.crop((0, 0, image.width, rows))
            band.putalpha(ImageChops.multiply(band.getchannel("A"), gradient.resize((image.width, rows))))
            image.paste(band, (0, 0))
        self.effects.present(image, self.x + left, self.y - height + round(top) + upper)

    def _glow_sprite(self, key_width, black):
        width = max(2, round(key_width - 2))
        cache = self.__dict__.setdefault("_glow_sprites", {})
        key = (width, black)
        if key not in cache:
            pad = max(8, round(width * 1.2))
            cap = max(4, round(width * .55))
            size = (width + pad * 2, cap * 4)
            scale = 3
            high_size = (size[0] * scale, size[1] * scale)
            box = (pad*scale, cap*scale//2, (pad+width)*scale-1, (size[1]-cap//2)*scale-1)
            mask = self.Image.new("L", high_size, 0)
            self.Draw.Draw(mask).rounded_rectangle(box, radius=max(2, width*scale//4), fill=255)
            blurred = mask.filter(self.Filter.GaussianBlur(max(3, width*.4)*scale))
            glow = self.Image.new("RGBA", high_size, (255, 108, 157, 0))
            glow.putalpha(blurred.point(lambda value: round(value*.75)))
            edge = self.Image.new("RGBA", high_size, (255, 172, 195, 0))
            edge.putalpha(mask.filter(self.Filter.GaussianBlur(max(1, width*.08)*scale)))
            glow.alpha_composite(edge)
            core = self.Image.new("RGBA", high_size, (255, 209, 221, 0) if black else (255, 236, 241, 0))
            core.putalpha(mask)
            glow.alpha_composite(core)
            cache[key] = glow.resize(size, self.Image.Resampling.LANCZOS), cap
        return cache[key]

    def _impact_sprite(self, unit):
        size = max(8, round(unit * 2.4))
        cache = self.__dict__.setdefault("_impact_sprites", {})
        if size not in cache:
            sprite = self.Image.new("RGBA", (size, size))
            pixels = sprite.load()
            for y in range(size):
                for x in range(size):
                    d = math.hypot(x-size/2, y-size/2)/(size/2)
                    if d < 1:
                        pixels[x,y] = (255, round(145+110*max(0,1-d*3)), round(175+80*max(0,1-d*3)), round(220*(1-d)**2))
            cache[size] = sprite
        return cache[size]

    def _keys(self):
        """Return ({midi: (x, w)}, {midi: (x, w, h)}, unit, left, top, key_h, margin)."""
        margin = max(6, self.width * .015)
        left, inner = margin, self.width - 2 * margin
        top, key_h = self.height * .06, self.height * .88
        whites_pitch = [m for m in range(LOW, HIGH + 1) if m % 12 not in BLACK_PITCH]
        unit = inner / len(whites_pitch)
        whites, index = {}, 0
        for midi in range(LOW, HIGH + 1):
            if midi % 12 in BLACK_PITCH:
                continue
            whites[midi] = (left + index * unit, unit)
            index += 1
        black_w, black_h = unit * .6, key_h * .62
        blacks = {}
        for midi, (x, w) in whites.items():
            if (midi + 1) % 12 in BLACK_PITCH and midi + 1 <= HIGH:
                blacks[midi + 1] = (x + w - black_w / 2, black_w, black_h)
        return whites, blacks, unit, left, top, key_h, margin

    # ---------- rendering ----------
    def _font(self, size):
        size = max(10, round(size * 2))
        if size not in self._fonts:
            fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            self._fonts[size] = self.Font.truetype(str(fonts / "msyh.ttc"), size)
        return self._fonts[size]

    def render(self):
        style = (self.width, self.height, self.settings["brightness"], self.settings["stroke"])
        if getattr(self, "_render_style", None) != style:
            self._render_style = style
            self._key_tiles = {}
            self._chrome_state = None
            self._base_image = self._render_full(active=set(), show_chrome=False)
        image = self._base_image.copy()
        for midi in sorted(self.active):
            if midi not in getattr(self, "_key_boxes", {}):
                continue
            if midi not in self._key_tiles:
                x1, y1, x2, y2 = self._key_boxes[midi]
                clip = (max(0, math.floor(x1) - 3), max(0, math.floor(y1) - 3),
                        min(self.width, math.ceil(x2) + 3), min(self.height, math.ceil(y2) + 3))
                self._key_tiles[midi] = (clip, self._render_full(active={midi}, crop=clip, show_chrome=False))
            clip, tile = self._key_tiles[midi]
            image.alpha_composite(tile, clip[:2])
        chrome = (self.hover, self.panel, self.root.state() == "withdrawn")
        if chrome != self._chrome_state:
            self._chrome_image = self._render_full(active=set(), only_chrome=True)
            self._chrome_state = chrome
        if self.hover or self.panel:
            image.alpha_composite(self._chrome_image)
        return image

    def _render_full(self, active=None, crop=None, show_chrome=True, only_chrome=False):
        active = self.active if active is None else active
        S = 2
        image = self.Image.new("RGBA", (self.width * S, self.height * S), (0, 0, 0, 0))
        draw = self.Draw.Draw(image)
        if show_chrome:
            self.hits, self.sliders = {}, {}
        whites, blacks, unit, left, top, key_h, margin = self._keys()
        if crop:
            # Only keys near this tile can contribute to its pixels or Lanczos edge.
            left_edge, right_edge = crop[0] - 4, crop[2] + 4
            whites = {midi: key for midi, key in whites.items()
                      if key[0] - unit <= right_edge and key[0] + key[1] >= left_edge}
            blacks = {midi: key for midi, key in blacks.items()
                      if key[0] - unit <= right_edge and key[0] + key[1] >= left_edge}
        inner = self.width - 2 * margin
        radius = max(2, unit * .08)

        def rect(box, fill, outline=None, width=1, rad=radius):
            draw.rounded_rectangle(tuple(round(v * S) for v in box), radius=rad * S,
                                   fill=fill, outline=outline, width=max(1, round(width * S)))

        if not only_chrome:
            if not crop:
                self._key_boxes = {midi: (x, top, x + w, top + key_h) for midi, (x, w) in whites.items()}
                self._key_boxes.update({midi: (x, top, x + w, top + h) for midi, (x, w, h) in blacks.items()})

            stroke = self.settings["stroke"]
            # faint backing keeps white outlines readable on bright apps
            rect((left - 4, top - 4, left + inner + 4, top + key_h + 4), (0, 0, 0, 26), None, 1, radius + 4)
            rect((left, top, left + inner, top + key_h), None, (255, 255, 255, 225), stroke * 1.6, radius)

            down_whites = {m for m in active if m in whites}
            down_blacks = {m for m in active if m in blacks}

            # 光晕按单个琴键裁剪：只允许 1px 内缩的柔边，绝不越过键边界染到相邻键
            for midi in active:
                box = self._key_boxes.get(midi)
                if not box:
                    continue
                pad = 1.0
                gx1 = max(0, math.floor((box[0] - pad) * S))
                gy1 = max(0, math.floor((box[1] - pad) * S))
                gx2 = min(image.width, math.ceil((box[2] + pad) * S))
                gy2 = min(image.height, math.ceil((box[3] + pad) * S))
                tile = self.Image.new("RGBA", (max(1, gx2 - gx1), max(1, gy2 - gy1)), (0, 0, 0, 0))
                self.Draw.Draw(tile).rounded_rectangle(
                    (round(box[0] * S) - gx1, round(box[1] * S) - gy1,
                     round(box[2] * S) - gx1, round(box[3] * S) - gy1),
                    radius=radius * S, fill=(*COLOR, 120))
                image.alpha_composite(tile.filter(self.Filter.GaussianBlur(1.5 * S)), (gx1, gy1))
            draw = self.Draw.Draw(image)

            # white key dividers; the segment swallowed by a black key is skipped
            for midi, (x, w) in whites.items():
                divider = x + w
                if divider > left + inner - .5:
                    continue
                covered = midi + 1 in blacks
                y_start = top + blacks[midi + 1][2] + 1.2 if covered else top
                draw.line((round(divider * S), round(y_start * S), round(divider * S), round((top + key_h) * S)),
                          fill=(255, 255, 255, OUTLINE_W), width=max(1, round(stroke * .85 * S)))

            for midi in down_whites:
                x, w = whites[midi]
                self._fill_key(image, draw, (x + .4, top, x + w - .4, top + key_h), radius, S)

            # Black keys stay transparent. A hard-edged rectangle is punched out of
            # the layer so no anti-aliased pink fringe survives at the key border.
            for midi, (x, w, h) in blacks.items():
                if midi in down_blacks:
                    continue
                lx, ly = round(x * S), round((top + 1.2) * S)
                # 底部收在黑键描边内侧，让描边盖住挖空边界，避免留下一圈透明缝
                lw, lh = max(1, round(w * S)), max(1, round((h - 2.4) * S))
                image.paste((0, 0, 0, 0), (lx, ly, lx + lw, ly + lh))
            draw = self.Draw.Draw(image)
            for midi, (x, w, h) in blacks.items():
                box = (x, top, x + w, top + h)
                if midi in down_blacks:
                    self._fill_key(image, draw, box, max(2, radius - 1), S)
                else:
                    rect(box, None, (255, 255, 255, OUTLINE_B), stroke * 1.6, max(2, radius - 1))

            for midi, (x, w) in whites.items():
                if midi % 12 == 0:
                    draw.text((round((x + w / 2) * S), round((top + key_h - self.height * .05) * S)),
                              note_name(midi), font=self._font(self.height * .05),
                              fill=(255, 255, 255, 150), anchor="mm")

        if show_chrome and self.hover:
            toolbar = (("settings", "设置", 76), ("center", "居中", 60),
                       ("main", "恢复界面" if self.root.state() == "withdrawn" else "隐藏主界面", 115),
                       ("hide", "×", 38))
            x = self.width - margin - sum(w + 8 for _, _, w in toolbar) + 8
            y = 2 if self.height < 150 else 6
            for action, title, width in toolbar:
                box = (x, y, x + width, y + 34)
                selected = action == "settings" and self.panel
                rect(box, (45, 29, 35, 250) if selected else (24, 26, 30, 245),
                     (*COLOR, 160) if selected else (255, 255, 255, 65), 1, 17)
                draw.text((round((x + width / 2) * S), round((y + 17) * S)), title, font=self._font(12), anchor="mm")
                self.hits[action] = box
                x += width + 8

        if show_chrome and self.panel:
            # 横排面板：窗口本身只有一条窄条，竖排面板会超出分层窗口被裁掉
            panel_w = min(660, self.width - 2 * margin)
            panel_h = min(96, self.height - 10)
            px = self.width - margin - panel_w
            py = self.height - panel_h - 5
            self.panel_box = (px, py, px + panel_w, py + panel_h)
            rect(self.panel_box, (21, 21, 24, 255), (255, 255, 255, 50), 1, 12)
            draw.text((round((px + 16) * S), round((py + 15) * S)), "钢琴设置", font=self._font(12), anchor="lm")
            draw.text((round((px + panel_w - 20) * S), round((py + 15) * S)), "×", font=self._font(13), anchor="mm")
            self.hits["panel_close"] = (px + panel_w - 34, py + 2, px + panel_w - 4, py + 30)
            entries = (("brightness", "高亮亮度", f'{self.settings["brightness"]:.0f}%', 0, 100),
                       ("stroke", "轮廓粗细", f'{self.settings["stroke"]:.1f} px', .7, 4),
                       ("scale", "钢琴大小", f'{self.width / BASE_WIDTH * 100:.0f}%', 50, self._clamp_width(1800) / BASE_WIDTH * 100))
            gap = 16
            cell = (panel_w - 32 - gap * 2) / 3
            for index, (key, title, value, lo, hi) in enumerate(entries):
                cx = px + 16 + index * (cell + gap)
                draw.text((round(cx * S), round((py + 38) * S)), title, font=self._font(10),
                          fill=(214, 214, 220, 255), anchor="lm")
                draw.text((round((cx + cell) * S), round((py + 38) * S)), value, font=self._font(10),
                          fill=(190, 190, 198, 255), anchor="rm")
                track_y = py + 62
                current = self.width / BASE_WIDTH * 100 if key == "scale" else self.settings[key]
                ratio = (current - lo) / max(.01, hi - lo)
                thumb = cx + max(0, min(1, ratio)) * cell
                rect((cx, track_y - 1.5, cx + cell, track_y + 1.5), (58, 58, 64, 255), None, 1, 1)
                rect((cx, track_y - 1.5, max(cx + 1, thumb), track_y + 1.5), (*COLOR, 255), None, 1, 1)
                draw.ellipse(((thumb - 5) * S, (track_y - 5) * S, (thumb + 5) * S, (track_y + 5) * S), fill="white")
                self.sliders[key] = (cx, cx + cell, track_y, lo, hi)

        if crop:
            image = image.crop(tuple(v * S for v in crop))
            return image.resize((crop[2] - crop[0], crop[3] - crop[1]), self.Image.Resampling.LANCZOS)
        return image.resize((self.width, self.height), self.Image.Resampling.LANCZOS)

    def _fill_key(self, image, draw, box, radius, S):
        """Vertical FF8099 gradient with a white outline, drawn over the key box."""
        x1, y1, x2, y2 = box
        key = self.Image.new("RGBA", (max(1, round((x2 - x1) * S)), max(1, round((y2 - y1) * S))))
        paint = self.Draw.Draw(key)
        strength = self.settings["brightness"] / 100
        for row in range(key.height):
            t = row / max(1, key.height - 1)
            paint.line((0, row, key.width, row),
                       fill=(*COLOR, round((176 + 79 * strength) * (1 - .22 * t))))
        mask = self.Image.new("L", key.size)
        self.Draw.Draw(mask).rounded_rectangle((0, 0, key.width - 1, key.height - 1), radius=radius * S, fill=255)
        image.paste(key, (round(x1 * S), round(y1 * S)), mask)
        draw.rounded_rectangle(tuple(round(v * S) for v in box), radius=radius * S,
                               outline=(255, 255, 255, 250), width=max(1, round(self.settings["stroke"] * 1.3 * S)))

    # ---------- window ----------
    def _paint(self):
        self.dirty = False
        resizing = self.gesture and (self.gesture[0] == "resize" or
                                     (self.gesture[0] == "slider" and self.gesture[1] == "scale"))
        if resizing and getattr(self, "_last_image", None) is not None:
            image = self._last_image.resize((self.width, self.height), self.Image.Resampling.BILINEAR)
        else:
            image = self.render()
            self._last_image = image
        self.surface.present(image, self.x, self.y)

    def show(self):
        if self.visible:
            return
        self._refresh_desktop()
        self.visible, self.hover, self.dirty = True, False, True
        self._paint()
        self._paint_effects(time.monotonic())
        self.effects.user.ShowWindow(self.effects.hwnd, 4)
        self.surface.user.ShowWindow(self.surface.hwnd, 4)
        self.on_visibility(True)
        self._tick()

    def hide(self):
        if self._timer:
            self.root.after_cancel(self._timer)
            self._timer = None
        self.visible, self.panel, self.gesture = False, False, None
        self._next_frame = None
        self.trails.clear()
        self.surface.user.ReleaseCapture()
        self.surface.user.ShowWindow(self.surface.hwnd, 0)
        self.effects.user.ShowWindow(self.effects.hwnd, 0)
        self.on_visibility(False)
        self._changed()

    def destroy(self):
        if self.disposed:
            return
        self.disposed = True
        for timer in (self._timer, self._save_timer):
            if timer:
                self.root.after_cancel(timer)
        self._timer = self._save_timer = None
        self.surface.destroy()
        self.effects.destroy()

    def _tick(self):
        self._timer = None
        if not self.visible or self.disposed:
            return
        if getattr(self, "_native_errors", None):
            raise self._native_errors.popleft()
        if self._layout_dirty:
            self._refresh_desktop()
        pending = list(getattr(self, "_native_events", ()))
        if getattr(self, "_native_events", None):
            self._native_events.clear()
        for message, wparam, lparam, cursor in pending:
            self._input_cursor = cursor
            self._handle_input(self.surface.hwnd, message, wparam, lparam)
            if not self.visible or self.disposed:
                break
        if not self.visible or self.disposed:
            return
        p = POINT()
        self.surface.user.GetCursorPos(C.byref(p))
        inside = self.x <= p.x < self.x + self.width and self.y <= p.y < self.y + self.height
        now = time.monotonic()
        if inside:
            self.last_inside = now
        hover = inside or self.panel or bool(self.gesture) or now - self.last_inside < .25
        if hover != self.hover:
            self.hover, self.dirty = hover, True
        if self.dirty:
            self._paint()
        if self.trails or getattr(self, "_effects_were_active", False) or self.gesture:
            self._paint_effects(now)
        self._effects_were_active = bool(self.trails)
        if self.trails or self.gesture:
            # Schedule against a deadline to avoid accumulating paint/pump delays.
            finished = time.monotonic()
            deadline = (self._next_frame if self._next_frame is not None else now) + FRAME_INTERVAL
            if deadline <= finished:
                deadline += (math.floor((finished - deadline) / FRAME_INTERVAL) + 1) * FRAME_INTERVAL
            self._next_frame = deadline
            delay = max(1, round((deadline - finished) * 1000))
        else:
            self._next_frame = None
            delay = 20
        self._timer = self.root.after(delay, self._tick)

    def _inside(self, x, y, box):
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def _edge(self, x, y):
        if self.panel and self._inside(x, y, getattr(self, "panel_box", (0, 0, 0, 0))):
            return 0
        if self.height * .06 <= y <= self.height * .94:
            margin = max(6, self.width * .015)
            if abs(x - margin) <= 8:
                return -1
            if abs(x - (self.width - margin)) <= 8:
                return 1
        return 0

    def _slider(self, key, x, track=None):
        left, right, _, lo, hi = track or self.sliders[key]
        value = lo + max(0, min(1, (x - left) / (right - left))) * (hi - lo)
        if key == "scale":
            self._resize(BASE_WIDTH * value / 100)
        else:
            self.settings[key] = round(value, 1)
            self._render_style = None
        self.dirty = True

    def _resize(self, width):
        self.width = self._clamp_width(width)
        self.height = self._height()
        self._clamp_position()
        self.settings["scale"] = self.width / BASE_WIDTH * 100
        self._render_style = None
        self.dirty = True

    def _dispatch(self, hwnd, message, wparam, lparam):
        try:
            if getattr(self, "_native_events", None) is None:
                from collections import deque
                self._native_events, self._native_errors = deque(), deque()
            if message in (0x7E, 0x2E0):
                self._layout_dirty = True
            if message == 0x21:
                return 3
            if message == 0x14:
                return 1
            if message in (0x201, 0x200, 0x202, 0x215, 0x10):
                if message == 0x200 and not (wparam & 1):
                    return 0
                p = POINT()
                self._native_user.GetCursorPos(C.byref(p))
                if message == 0x201:
                    self._native_user.SetCapture(hwnd)
                event = (message, wparam, lparam, (p.x, p.y))
                if message == 0x200 and self._native_events and self._native_events[-1][0] == 0x200:
                    self._native_events[-1] = event
                else:
                    self._native_events.append(event)
                if message == 0x202:
                    self._native_user.ReleaseCapture()
                return 0
            if message == 0x20:
                p = POINT()
                self._native_user.GetCursorPos(C.byref(p))
                px, py = p.x - self.x, p.y - self.y
                self._set_cursor(self._edge(px, py), px, py)
                return 1
            return self._native_user.DefWindowProcW(hwnd, message, wparam, lparam)
        except Exception as error:
            if getattr(self, "_native_errors", None) is not None:
                self._native_errors.append(error)
            return 0

    def _set_cursor(self, edge, px, py):
        control = any(self._inside(px, py, b) for b in self.hits.values())
        cursor = 32644 if edge else 32649 if control else 32646
        user = self.surface.user
        user.SetCursor(user.LoadCursorW(None, cursor))

    def _handle_input(self, hwnd, message, wparam, lparam):
        surface = getattr(self, "surface", None)
        if message == 0x21:
            return 3
        if message == 0x14:
            return 1
        if not surface:
            return self._native_user.DefWindowProcW(hwnd, message, wparam, lparam)
        user = surface.user
        x = C.c_short(lparam & 0xffff).value
        y = C.c_short((lparam >> 16) & 0xffff).value
        if message == 0x20:
            self._set_cursor(self._edge(x, y), x, y)
            return 1
        if message == 0x201:
            self.hover, self.dirty = True, True
            for action, box in reversed(list(self.hits.items())):
                if self._inside(x, y, box):
                    if action == "settings":
                        self.panel = not self.panel
                    elif action == "center":
                        self.center()
                    elif action == "panel_close":
                        self.panel = False
                    elif action == "main":
                        if self.root.state() == "withdrawn":
                            self.root.deiconify()
                            self.root.lift()
                        else:
                            self.root.withdraw()
                    elif action == "hide":
                        self.hide()
                    return 0
            if self.panel and self._inside(x, y, self.panel_box):
                for key, track in self.sliders.items():
                    if track[0] - 10 <= x <= track[1] + 10 and abs(y - track[2]) <= 16:
                        self.gesture = ("slider", key, track, self.x, self.y)
                        self._slider(key, x, track)
                        return 0
                return 0
            edge = self._edge(x, y)
            p = POINT(*self._input_cursor)
            self.gesture = ("resize", edge, p.x, self.width, self.x) if edge else ("drag", p.x - self.x, p.y - self.y)
            return 0
        if message == 0x200 and self.gesture:
            p = POINT(*self._input_cursor)
            kind, *args = self.gesture
            if kind == "drag":
                old = (self.x, self.y)
                self.x, self.y = p.x - args[0], p.y - args[1]
                self._clamp_position()
                if (self.x, self.y) != old:
                    user.SetWindowPos(hwnd, None, self.x, self.y, 0, 0, 0x15)
            elif kind == "resize":
                edge, start, width, old_x = args
                self._resize(width + (p.x - start) * edge)
                if edge < 0:
                    self.x = old_x + width - self.width
                    self._clamp_position()
            else:
                key, track, origin_x, _ = args
                self._slider(key, p.x - origin_x, track)
            return 0
        if message == 0x202:
            if self.gesture:
                self.gesture = None
                self.dirty = True
                self._changed()
            return 0
        if message == 0x215:
            if self.gesture:
                self.gesture = None
                self.dirty = True
                self._changed()
            return 0
        if message == 0x10:
            self.hide()
            return 0
        return user.DefWindowProcW(hwnd, message, wparam, lparam)
