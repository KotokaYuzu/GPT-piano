"""Borderless, per-pixel-alpha keyboard that never takes FreePiano's focus.

The Tk UI thread owns this native layered window; Tk's message pump dispatches
its mouse messages. Rendering uses Pillow, with premultiplied BGRA supplied to
UpdateLayeredWindow. No keyboard hook or synthetic input is added here.
"""
from __future__ import annotations

import ctypes as C
from ctypes import wintypes as W
import math
import os
from pathlib import Path
import time
from collections import deque


COLOR = (255, 128, 153)
BACKGROUND_ALPHA = 26  # 极淡黑底：白描边在亮色应用上仍可读，键身保持透明
EDGE_ALPHA = 215        # 键帽白描边
BASE_WIDTH = 1000
ROWS = (
    (("~", "`", 1, "~"),) + tuple((k, k, 1, s) for k, s in zip("1234567890-=", "!@#$%^&*()_+")) + (("Backspace", "Backspace", 2, ""),),
    (("Tab", "Tab", 1.5, ""),) + tuple((k, k, 1, "") for k in "QWERTYUIOP") + (("[", "[", 1, "{"), ("]", "]", 1, "}"), ("\\", "\\", 1.5, "|")),
    (("Caps", "Caps", 1.75, ""),) + tuple((k, k, 1, "") for k in "ASDFGHJKL") + ((";", ";", 1, ":"), ("'", "'", 1, '"'), ("Enter", "Enter", 2.25, "")),
    (("Shift", "Shift", 2.25, ""),) + tuple((k, k, 1, "") for k in "ZXCVBNM") + ((",", ",", 1, "<"), (".", ".", 1, ">"), ("/", "/", 1, "?"), ("RShift", "Shift", 2.75, "")),
    (("Ctrl", "Ctrl", 1.25, ""), ("Win", "Win", 1.25, ""), ("Alt", "Alt", 1.25, ""), ("Space", "Space", 6.25, ""), ("RAlt", "Alt", 1.25, ""), ("Fn", "Fn", 1.25, ""), ("Menu", "Menu", 1.25, ""), ("RCtrl", "Ctrl", 1.25, "")),
)


def clean_settings(data):
    data = data if isinstance(data, dict) else {}
    def number(name, default, lo, hi):
        try:
            value = float(data.get(name, default))
            return max(lo, min(hi, value)) if math.isfinite(value) else default
        except (TypeError, ValueError):
            return default
    return {"brightness": number("brightness", 46, 0, 100),
            "stroke": number("stroke", 1.8, .7, 4),
            "scale": number("scale", 100, 50, 150),
            "x": number("x", -1, -30000, 30000),
            "y": number("y", -1, -30000, 30000)}


def desktop_layout():
    """Monitor work areas in the same desktop coordinates as GetCursorPos."""
    user = C.WinDLL("user32", use_last_error=True)
    class MONITORINFO(C.Structure):
        _fields_ = [("size", W.DWORD), ("monitor", W.RECT),
                    ("work", W.RECT), ("flags", W.DWORD)]
    callback_type = C.WINFUNCTYPE(W.BOOL, W.HANDLE, W.HDC, C.POINTER(W.RECT), W.LPARAM)
    user.GetMonitorInfoW.argtypes = [W.HANDLE, C.POINTER(MONITORINFO)]
    user.GetMonitorInfoW.restype = W.BOOL
    user.EnumDisplayMonitors.argtypes = [W.HDC, C.POINTER(W.RECT), callback_type, W.LPARAM]
    user.EnumDisplayMonitors.restype = W.BOOL
    areas, primary = [], []
    @callback_type
    def collect(handle, dc, rect, data):
        info = MONITORINFO(size=C.sizeof(MONITORINFO))
        if user.GetMonitorInfoW(handle, C.byref(info)):
            r = info.work
            area = (r.left, r.top, r.right, r.bottom)
            areas.append(area)
            if info.flags & 1:
                primary.append(area)
        return True
    if not user.EnumDisplayMonitors(None, None, collect, 0) or not areas:
        raise C.WinError(C.get_last_error())
    return tuple(areas), (primary or areas)[0]


def desktop_bounds(areas):
    return (min(r[0] for r in areas), min(r[1] for r in areas),
            max(r[2] for r in areas), max(r[3] for r in areas))


def fit_position(x, y, width, height, bounds):
    left, top, right, bottom = bounds
    return (max(left, min(x, max(left, right - width))),
            max(top, min(y, max(top, bottom - height))))


def recover_position(x, y, width, height, areas):
    # Keep positions spanning displays; recover only if no useful part is on
    # any connected monitor (e.g. after unplugging a saved secondary screen).
    if any(min(x + width, r) - max(x, l) >= 64 and
           min(y + height, b) - max(y, t) >= 64 for l, t, r, b in areas):
        return x, y
    candidates = [fit_position(x, y, width, height, area) for area in areas]
    return min(candidates, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)


class POINT(C.Structure):
    _fields_ = [("x", W.LONG), ("y", W.LONG)]


class SIZE(C.Structure):
    _fields_ = [("cx", W.LONG), ("cy", W.LONG)]


class BLEND(C.Structure):
    _fields_ = [("op", C.c_ubyte), ("flags", C.c_ubyte),
                ("alpha", C.c_ubyte), ("format", C.c_ubyte)]


class BITMAPINFO(C.Structure):
    _fields_ = [("size", W.DWORD), ("width", W.LONG), ("height", W.LONG),
                ("planes", W.WORD), ("bits", W.WORD), ("compression", W.DWORD),
                ("image_size", W.DWORD), ("xppm", W.LONG), ("yppm", W.LONG),
                ("used", W.DWORD), ("important", W.DWORD)]


class LayeredSurface:
    """Explicit pointer signatures matter on 64-bit Python/Windows."""
    def __init__(self, dispatch):
        self.user = C.WinDLL("user32", use_last_error=True)
        self.gdi = C.WinDLL("gdi32", use_last_error=True)
        self.kernel = C.WinDLL("kernel32", use_last_error=True)
        self.proc_type = C.WINFUNCTYPE(C.c_ssize_t, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        class WNDCLASS(C.Structure):
            _fields_ = [("style", W.UINT), ("proc", self.proc_type),
                        ("cls_extra", C.c_int), ("wnd_extra", C.c_int),
                        ("instance", W.HINSTANCE), ("icon", W.HICON),
                        ("cursor", W.HANDLE), ("brush", W.HBRUSH),
                        ("menu", W.LPCWSTR), ("name", W.LPCWSTR)]
        signatures = (
            (self.kernel, "GetModuleHandleW", [W.LPCWSTR], W.HMODULE),
            (self.user, "RegisterClassW", [C.POINTER(WNDCLASS)], W.WORD),
            (self.user, "UnregisterClassW", [W.LPCWSTR, W.HINSTANCE], W.BOOL),
            (self.user, "CreateWindowExW", [W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD, C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p], W.HWND),
            (self.user, "DefWindowProcW", [W.HWND, W.UINT, W.WPARAM, W.LPARAM], C.c_ssize_t),
            (self.user, "DestroyWindow", [W.HWND], W.BOOL),
            (self.user, "ShowWindow", [W.HWND, C.c_int], W.BOOL),
            (self.user, "SetWindowPos", [W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT], W.BOOL),
            (self.user, "SetCapture", [W.HWND], W.HWND),
            (self.user, "ReleaseCapture", [], W.BOOL),
            (self.user, "GetCursorPos", [C.POINTER(POINT)], W.BOOL),
            (self.user, "LoadCursorW", [W.HINSTANCE, C.c_void_p], W.HANDLE),
            (self.user, "SetCursor", [W.HANDLE], W.HANDLE),
            (self.user, "GetDC", [W.HWND], W.HDC),
            (self.user, "ReleaseDC", [W.HWND, W.HDC], C.c_int),
            (self.user, "UpdateLayeredWindow", [W.HWND, W.HDC, C.POINTER(POINT), C.POINTER(SIZE), W.HDC, C.POINTER(POINT), W.DWORD, C.POINTER(BLEND), W.DWORD], W.BOOL),
            (self.gdi, "CreateCompatibleDC", [W.HDC], W.HDC),
            (self.gdi, "CreateDIBSection", [W.HDC, C.POINTER(BITMAPINFO), W.UINT, C.POINTER(C.c_void_p), W.HANDLE, W.DWORD], W.HBITMAP),
            (self.gdi, "SelectObject", [W.HDC, W.HGDIOBJ], W.HGDIOBJ),
            (self.gdi, "DeleteObject", [W.HGDIOBJ], W.BOOL),
            (self.gdi, "DeleteDC", [W.HDC], W.BOOL),
        )
        for dll, name, args, result in signatures:
            method = getattr(dll, name)
            method.argtypes, method.restype = args, result
        dispatch.__self__._native_user = self.user
        self.callback = self.proc_type(dispatch)
        self.instance = self.kernel.GetModuleHandleW(None)
        self.class_name = f"GPTFloatingKeyboard_{id(self)}"
        self.cls = WNDCLASS(proc=self.callback, instance=self.instance, name=self.class_name)
        if not self.user.RegisterClassW(C.byref(self.cls)):
            raise C.WinError(C.get_last_error())
        # WS_EX_LAYERED | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST
        self.hwnd = self.user.CreateWindowExW(0x08080088, self.class_name, "GPT 悬浮键盘", 0x80000000,
                                              0, 0, 1, 1, None, None, self.instance, None)
        if not self.hwnd:
            self.user.UnregisterClassW(self.class_name, self.instance)
            raise C.WinError(C.get_last_error())

    def present(self, image, x, y):
        from PIL import Image, ImageChops
        r, g, b, a = image.split()
        premultiplied = Image.merge("RGBA", (ImageChops.multiply(r, a), ImageChops.multiply(g, a), ImageChops.multiply(b, a), a))
        pixels = premultiplied.tobytes("raw", "BGRA")
        screen = self.user.GetDC(None)
        dc, bitmap, old = None, None, None
        try:
            dc = self.gdi.CreateCompatibleDC(screen)
            info = BITMAPINFO(size=C.sizeof(BITMAPINFO), width=image.width, height=-image.height, planes=1, bits=32)
            bits = C.c_void_p()
            bitmap = self.gdi.CreateDIBSection(screen, C.byref(info), 0, C.byref(bits), None, 0)
            if not dc or not bitmap or not bits.value:
                raise C.WinError(C.get_last_error())
            old = self.gdi.SelectObject(dc, bitmap)
            C.memmove(bits, pixels, len(pixels))
            if not self.user.UpdateLayeredWindow(self.hwnd, screen, C.byref(POINT(x, y)),
                                                 C.byref(SIZE(*image.size)), dc, C.byref(POINT(0, 0)),
                                                 0, C.byref(BLEND(0, 0, 255, 1)), 2):
                raise C.WinError(C.get_last_error())
        finally:
            if old:
                self.gdi.SelectObject(dc, old)
            if bitmap:
                self.gdi.DeleteObject(bitmap)
            if dc:
                self.gdi.DeleteDC(dc)
            self.user.ReleaseDC(None, screen)

    def destroy(self):
        self.user.DestroyWindow(self.hwnd)
        self.user.UnregisterClassW(self.class_name, self.instance)


class FloatingKeyboard:
    def __init__(self, root, settings=None, on_change=lambda: None, on_visibility=lambda visible: None):
        if os.name != "nt":
            raise RuntimeError("透明悬浮键盘需要 Windows。")
        from PIL import Image, ImageDraw, ImageFont, ImageFilter
        self.Image, self.Draw, self.Font, self.Filter = Image, ImageDraw, ImageFont, ImageFilter
        self.root, self.on_change, self.on_visibility = root, on_change, on_visibility
        self.settings = clean_settings(settings)
        self.mapping, self.active, self.active_keys = {}, set(), set()
        self.visible = self.disposed = self.hover = self.panel = False
        self.gesture = None
        self.dirty = True
        self._timer = self._save_timer = None
        self._fonts = {}
        self.hits, self.sliders = {}, {}
        self.last_inside = 0
        self._native_events = deque()
        self._native_errors = deque()
        self.work_areas, self.primary_area = desktop_layout()
        self.desktop = desktop_bounds(self.work_areas)
        self._layout_dirty = False
        self.width = self._clamp_width(BASE_WIDTH * self.settings["scale"] / 100)
        self.height = self._height()
        left, top, right, bottom = self.primary_area
        saved = isinstance(settings, dict) and "x" in settings and "y" in settings and (self.settings["x"], self.settings["y"]) != (-1, -1)
        self.x = int(self.settings["x"] if saved else (left + right - self.width) / 2)
        self.y = int(self.settings["y"] if saved else bottom - self.height - 40)
        self._clamp_position()
        self.x, self.y = recover_position(self.x, self.y, self.width, self.height, self.work_areas)
        self.surface = LayeredSurface(self._dispatch)

    def _clamp_width(self, width):
        # Leave space for the taskbar and the hover toolbar, even at small displays.
        maximum = min(1500, max(min(r - l - 24, (b - t - 104) * 3)
                               for l, t, r, b in self.work_areas))
        return int(max(500, min(maximum, round(width))))

    def _height(self):
        return max(390, round(self.width / 3 + 66))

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

    def _changed(self):
        if self._save_timer:
            self.root.after_cancel(self._save_timer)
        self._save_timer = self.root.after(350, self._persist)

    def _persist(self):
        self._save_timer = None
        self.on_change()

    def set_mapping(self, mapping):
        self.mapping = dict(mapping)  # MIDI pitch -> actual FreePiano key name
        self.set_active(self.active)
        self.dirty = True

    def set_active(self, midis=()):
        self.active = set(midis)
        keys = {self.mapping[p] for p in self.active if p in self.mapping}
        if keys != self.active_keys:
            self.active_keys = keys
            self.dirty = True

    def show(self):
        if self.visible:
            return
        self._refresh_desktop()
        self.visible, self.hover, self.dirty = True, False, True
        self._paint()
        self.surface.user.ShowWindow(self.surface.hwnd, 4)  # SW_SHOWNOACTIVATE
        self.on_visibility(True)
        self._tick()

    def hide(self):
        if self._timer:
            self.root.after_cancel(self._timer)
            self._timer = None
        self.visible, self.panel, self.gesture = False, False, None
        self.surface.user.ReleaseCapture()
        self.surface.user.ShowWindow(self.surface.hwnd, 0)
        if self.root.state() == "withdrawn":
            self.root.deiconify()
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

    def _tick(self):
        self._timer = None
        if not self.visible or self.disposed:
            return
        if self._native_errors:
            raise self._native_errors.popleft()
        if self._layout_dirty:
            self._refresh_desktop()
        # Window movement may synchronously enqueue more native messages.
        # Drain a snapshot so input cannot monopolize Tk's event loop.
        pending = list(self._native_events)
        self._native_events.clear()
        for message, wparam, lparam, cursor in pending:
            self._input_cursor = cursor
            self._handle_input(self.surface.hwnd, message, wparam, lparam)
            if not self.visible or self.disposed:
                self._native_events.clear()
                break
        if not self.visible or self.disposed:
            return
        p = POINT()
        self.surface.user.GetCursorPos(C.byref(p))
        inside = self.x <= p.x < self.x + self.width and self.y <= p.y < self.y + min(self.height, self.width / 3 + 66)
        now = time.monotonic()
        if inside:
            self.last_inside = now
        hover = inside or self.panel or bool(self.gesture) or now - self.last_inside < .25
        if hover != self.hover:
            self.hover, self.dirty = hover, True
        if self.dirty:
            self._paint()
        self._timer = self.root.after(12 if self.gesture else 20, self._tick)

    def _font(self, size):
        size = max(12, round(size * 2))
        if size not in self._fonts:
            fonts = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
            self._fonts[size] = self.Font.truetype(str(fonts / "msyh.ttc"), size)
        return self._fonts[size]

    def render(self):
        """Compose cached static pixels, changed keycaps, and toolbar."""
        style = (self.width, self.height, self.settings["brightness"], self.settings["stroke"])
        if getattr(self, "_render_style", None) != style:
            self._render_style = style
            self._key_tiles = {}
            self._chrome_state = None
            self._base_image = self._render_full(active_keys=set(), show_chrome=False)
        image = self._base_image.copy()
        for key in sorted(self.active_keys):
            if key not in self._key_boxes:
                continue
            if key not in self._key_tiles:
                x1, y1, x2, y2 = self._key_boxes[key]
                clip = (max(0, math.floor(x1) - 2), max(0, math.floor(y1) - 2),
                        min(self.width, math.ceil(x2) + 2), min(self.height, math.ceil(y2) + 2))
                tile = self._render_full(only_key=key, crop=clip, show_chrome=False)
                self._key_tiles[key] = (clip, tile)
            clip, tile = self._key_tiles[key]
            image.alpha_composite(tile, clip[:2])
        chrome = (self.hover, self.panel, self.root.state() == "withdrawn")
        if chrome != self._chrome_state:
            self._chrome_image = self._render_full(only_key="", backing=False)
            self._chrome_state = chrome
        if self.hover or self.panel:
            image.alpha_composite(self._chrome_image)
        return image

    def _render_full(self, only_key=None, crop=None, show_chrome=True, backing=True, active_keys=None):
        """Rasterize at 2x only on cache misses, preserving crisp lettering."""
        active_keys = self.active_keys if active_keys is None else active_keys
        S = 2
        # Keep the outside padding transparent, with a faint black backing
        # under the keyboard so white outlines remain readable on bright apps.
        image = self.Image.new("RGBA", (self.width * S, self.height * S))
        draw = self.Draw.Draw(image)
        if show_chrome:
            self.hits, self.sliders = {}, {}
        def rect(box, fill, outline=None, width=1, radius=8):
            draw.rounded_rectangle(tuple(round(v * S) for v in box), radius=radius * S,
                                   fill=fill, outline=outline, width=max(1, round(width * S)))
        def text(x, y, value, size=13, fill=(255, 255, 255, 255), anchor="mm"):
            draw.text((round(x * S), round(y * S)), value, font=self._font(size), fill=fill, anchor=anchor)
        margin = max(8, self.width * .012)
        unit = (self.width - 2 * margin) / 15
        top, gap = 57, max(4, unit * .08)
        key_bottom = top + unit * 5
        self.keyboard_box = (margin, top, self.width - margin, key_bottom)
        if backing:
            rect((margin - 3, top - 3, self.width - margin + 3, key_bottom + 3),
                 (0, 0, 0, BACKGROUND_ALPHA), radius=11)
        glow = self.Image.new("RGBA", image.size)
        glow_draw = self.Draw.Draw(glow)
        boxes = []
        if only_key is None:
            self._key_boxes = {}
        for row_index, row in enumerate(ROWS):
            offset = 0
            for key, label, units, shifted in row:
                x, y = margin + offset * unit, top + row_index * unit
                box = (x + gap / 2, y + gap / 2, x + unit * units - gap / 2, y + unit - gap / 2)
                if only_key is None:
                    self._key_boxes[key] = box
                if only_key is not None and key != only_key:
                    offset += units
                    continue
                down = key in active_keys
                boxes.append((box, key, label, shifted, down))
                if down:
                    glow_draw.rounded_rectangle(tuple(round(v * S) for v in box), radius=7 * S,
                                                fill=(*COLOR, round(self.settings["brightness"] * .78)))
                offset += units
        glow_box = glow.getbbox()
        if glow_box:
            glow_box = (max(0, glow_box[0] - 15 * S), max(0, glow_box[1] - 15 * S),
                        min(image.width, glow_box[2] + 15 * S), min(image.height, glow_box[3] + 15 * S))
            image.alpha_composite(glow.crop(glow_box).filter(self.Filter.GaussianBlur(5 * S)), glow_box[:2])
        draw = self.Draw.Draw(image)
        for box, key, label, shifted, down in boxes:
            x1, y1, x2, y2 = box
            alpha = round(self.settings["brightness"] * 2.55)
            if down and alpha:
                # A subtle top-to-bottom highlight, preserving the chosen hue.
                for sy in range(round(y1 * S), round(y2 * S) + 1):
                    opacity = round(alpha * (1 - .35 * (sy / S - y1) / (y2 - y1)))
                    draw.line((round(x1 * S), sy, round(x2 * S), sy), fill=(*COLOR, opacity))
                # Mask just this cap's corners, leaving the rest of the glow intact.
                cap = image.crop(tuple(round(v * S) for v in box))
                mask = self.Image.new("L", cap.size)
                self.Draw.Draw(mask).rounded_rectangle((0, 0, cap.width - 1, cap.height - 1), radius=7 * S, fill=255)
                image.paste(self.Image.new("RGBA", cap.size), (round(x1 * S), round(y1 * S)))
                image.paste(cap, (round(x1 * S), round(y1 * S)), mask)
                rect(box, None, (255, 255, 255, 250), self.settings["stroke"], 7)
            else:
                rect(box, None, (255, 255, 255, EDGE_ALPHA), self.settings["stroke"], 7)
            cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
            if shifted:
                text(cx, cy - unit * .17, shifted, unit * .18)
                text(cx, cy + unit * .17, label, unit * .21)
            elif key == "Space":
                draw.line(tuple(round(v * S) for v in (cx - unit * .23, cy - 2, cx - unit * .23, cy + 3, cx + unit * .23, cy + 3, cx + unit * .23, cy - 2)), fill="white", width=2)
            else:
                text(cx, cy, label, unit * (.26 if len(label) == 1 else .18))
        # Invisible edge hit strip provides borderless resizing.
        for box in (((margin - 5, top, margin - 1, key_bottom), (self.width - margin + 1, top, self.width - margin + 5, key_bottom)) if only_key is None else ()):
            draw.rectangle(tuple(round(v * S) for v in box), fill=(0, 0, 0, 1))
        if show_chrome and self.hover:
            toolbar = (("settings", "设置", 76), ("center", "居中", 60),
                       ("main", "恢复界面" if self.root.state() == "withdrawn" else "隐藏主界面", 115), ("hide", "×", 38))
            x = self.width - margin - sum(w + 8 for _, _, w in toolbar) + 8
            for action, title, width in toolbar:
                box = (x, 9, x + width, 45)
                selected = action == "settings" and self.panel
                rect(box, (45, 29, 35, 250) if selected else (24, 26, 30, 245),
                     (*COLOR, 160) if selected else (255, 255, 255, 65), radius=18)
                text(x + width / 2, 27, title)
                self.hits[action] = box
                x += width + 8
        if show_chrome and self.panel:
            pw, ph = 300, 290
            px, py = self.width - margin - pw, 52
            self.panel_box = (px, py, px + pw, py + ph)
            rect(self.panel_box, (21, 21, 24, 255), (255, 255, 255, 50), radius=14)
            text(px + 22, py + 29, "键盘设置", 15, anchor="lm")
            text(px + pw - 23, py + 28, "×", 17)
            self.hits["panel_close"] = (px + pw - 43, py + 7, px + pw - 5, py + 46)
            entries = (("brightness", "高亮亮度", f'{self.settings["brightness"]:.0f}%', 0, 100),
                       ("stroke", "轮廓粗细", f'{self.settings["stroke"]:.1f} px', .7, 4),
                       ("scale", "键盘大小", f'{self.width / BASE_WIDTH * 100:.0f}%', 50, min(150, self._clamp_width(1500) / 10)))
            for index, (key, title, value, lo, hi) in enumerate(entries):
                y = py + 73 + index * 73
                text(px + 22, y, title, anchor="lm")
                text(px + pw - 22, y, value, 12, (190, 190, 198, 255), "rm")
                left, right, track_y = px + 22, px + pw - 22, y + 25
                current = self.width / 10 if key == "scale" else self.settings[key]
                ratio = (current - lo) / max(.01, hi - lo)
                thumb = left + max(0, min(1, ratio)) * (right - left)
                rect((left, track_y - 1.5, right, track_y + 1.5), (58, 58, 64, 255), radius=1)
                rect((left, track_y - 1.5, max(left + 1, thumb), track_y + 1.5), (*COLOR, 255), radius=1)
                draw.ellipse(((thumb - 5) * S, (track_y - 5) * S, (thumb + 5) * S, (track_y + 5) * S), fill="white")
                self.sliders[key] = (left, right, track_y, lo, hi)
        if crop:
            image = image.crop(tuple(v * S for v in crop))
            return image.resize((crop[2] - crop[0], crop[3] - crop[1]), self.Image.Resampling.LANCZOS)
        return image.resize((self.width, self.height), self.Image.Resampling.LANCZOS)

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

    @staticmethod
    def _inside(x, y, box):
        return box[0] <= x <= box[2] and box[1] <= y <= box[3]

    def _slider(self, key, x, track=None):
        left, right, _, lo, hi = track or self.sliders[key]
        value = lo + max(0, min(1, (x - left) / (right - left))) * (hi - lo)
        if key == "scale":
            self._resize(BASE_WIDTH * value / 100)
        else:
            self.settings[key] = round(value, 1)
        self.dirty = True

    def _resize(self, width):
        self.width = self._clamp_width(width)
        self.height = self._height()
        self._clamp_position()
        self.settings["scale"] = self.width / 10
        self.dirty = True

    def _dispatch(self, hwnd, message, wparam, lparam):
        # Never enter Tcl/Tk from a ctypes WNDPROC. Tk temporarily releases the
        # GIL in its message pump; re-entering Tcl here can corrupt its thread
        # state. Queue input and process it in our normal Tk after callback.
        try:
            if message in (0x7E, 0x2E0):  # display layout / DPI changed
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
                edge = self._edge(px, py)
                control = any(self._inside(px, py, b) for b in self.hits.values())
                cursor = 32644 if edge else 32649 if control else 32646
                self._native_user.SetCursor(self._native_user.LoadCursorW(None, cursor))
                return 1
            return self._native_user.DefWindowProcW(hwnd, message, wparam, lparam)
        except Exception as error:
            self._native_errors.append(error)
            return 0

    def _handle_input(self, hwnd, message, wparam, lparam):
        surface = getattr(self, "surface", None)
        if message == 0x21:  # WM_MOUSEACTIVATE
            return 3  # MA_NOACTIVATE: mouse works, FreePiano keeps focus
        if message == 0x14:  # WM_ERASEBKGND; pixels are supplied by ULW
            return 1
        if not surface:
            return self._native_user.DefWindowProcW(hwnd, message, wparam, lparam)
        user = surface.user
        x = C.c_short(lparam & 0xffff).value
        y = C.c_short((lparam >> 16) & 0xffff).value
        if message == 0x20:  # WM_SETCURSOR
            p = POINT(*self._input_cursor)
            px, py = p.x - self.x, p.y - self.y
            edge = self._edge(px, py)
            control = any(self._inside(px, py, b) for b in self.hits.values())
            cursor = 32644 if edge else 32649 if control else 32646
            user.SetCursor(user.LoadCursorW(None, cursor))
            return 1
        if message == 0x201:  # WM_LBUTTONDOWN
            self.hover, self.dirty = True, True
            # Panel hits take priority over any underlying keyboard area.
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
        if message == 0x200 and self.gesture:  # WM_MOUSEMOVE
            p = POINT(*self._input_cursor)
            kind, *args = self.gesture
            if kind == "drag":
                old_position = (self.x, self.y)
                self.x, self.y = p.x - args[0], p.y - args[1]
                self._clamp_position()
                if (self.x, self.y) != old_position:
                    user.SetWindowPos(hwnd, None, self.x, self.y, 0, 0, 0x15)  # no-size/no-zorder/no-activate
            elif kind == "resize":
                edge, start, width, old_x = args
                self._resize(width + (p.x - start) * edge)
                if edge < 0:
                    self.x = old_x + width - self.width
                    self._clamp_position()
            else:
                key, track, origin_x, _ = args
                # Use screen-relative original track while resizing, avoiding
                # feedback when the panel's right-aligned position changes.
                self._slider(key, p.x - origin_x, track)
            return 0
        if message == 0x202:  # WM_LBUTTONUP
            if self.gesture:
                self.gesture = None
                self.dirty = True
                self._changed()
            return 0
        if message == 0x215:  # WM_CAPTURECHANGED
            if self.gesture:
                self.gesture = None
                self.dirty = True
                self._changed()
            return 0
        if message == 0x10:  # WM_CLOSE
            self.hide()
            return 0
        return user.DefWindowProcW(hwnd, message, wparam, lparam)

    def _edge(self, x, y):
        if self.panel and self._inside(x, y, getattr(self, "panel_box", (0, 0, 0, 0))):
            return 0
        box = getattr(self, "keyboard_box", (10, 57, self.width - 10, self.height))
        if box[1] <= y <= box[3]:
            if abs(x - box[0]) <= 8:
                return -1
            if abs(x - box[2]) <= 8:
                return 1
        return 0
