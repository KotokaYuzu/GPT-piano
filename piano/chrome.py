"""Rounded main-window controls; floating windows keep their original renderer."""
from __future__ import annotations

import ctypes
import os
import tkinter as tk
from tkinter import font as tkfont
from PIL import Image, ImageDraw, ImageTk


def rounded_surface(widget, width, height, radius, fill, outline=None):
    bitmap = Image.new("RGBA", (max(1,width)*3, max(1,height)*3))
    draw = ImageDraw.Draw(bitmap)
    draw.rounded_rectangle((1, 1, width*3-2, height*3-2), radius=radius*3, fill=fill,
                           outline=outline, width=3)
    return ImageTk.PhotoImage(bitmap.resize((width, height), Image.Resampling.LANCZOS), master=widget)


class RoundedCombobox(tk.Canvas):
    """Read-only rounded selector and rounded popup; keeps Tk selection events."""
    def __init__(self, parent, textvariable, values=(), state="readonly", width=20):
        self.variable = textvariable
        self.items = tuple(str(value) for value in values)
        self.mode = state
        self.popup = None
        self.popup_bindings = []
        self.image = None
        self.font = ("Microsoft YaHei UI", 10)
        self.font_metrics = tkfont.Font(font=self.font)
        super().__init__(parent, background=parent.cget("background"), width=max(64,width*8+38),
                         height=36, borderwidth=0, highlightthickness=0, takefocus=1, cursor="hand2")
        self.variable.trace_add("write", lambda *_: self.draw())
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Button-1>", lambda _: self.open_popup())
        self.bind("<space>", lambda _: self.open_popup())
        self.bind("<Return>", lambda _: self.open_popup())
        self.bind("<Alt-Down>", lambda _: self.open_popup())
        self.bind("<Up>", lambda _: self.step(-1))
        self.bind("<Down>", lambda _: self.step(1))
        self.bind("<FocusIn>", lambda _: self.draw())
        self.bind("<FocusOut>", lambda _: self.draw())

    def configure(self, cnf=None, **kwargs):
        if isinstance(cnf, dict):
            kwargs = dict(cnf, **kwargs)
        if "values" in kwargs:
            self.items = tuple(str(value) for value in kwargs.pop("values"))
            self.close_popup()
        if "state" in kwargs:
            self.mode = kwargs.pop("state")
            if self.mode == "disabled":
                self.close_popup()
        if kwargs:
            super().configure(**kwargs)
        self.draw()

    config = configure

    def cget(self, key):
        if key == "values":
            return self.items
        if key == "state":
            return self.mode
        return super().cget(key)

    def __getitem__(self, key):
        return self.cget(key)

    def get(self):
        return self.variable.get()

    def set(self, value):
        self.variable.set(value)

    def choose(self, value):
        if self.mode == "disabled" or str(value) not in self.items:
            return
        self.close_popup()
        self.variable.set(str(value))
        self.event_generate("<<ComboboxSelected>>")

    def step(self, direction):
        if self.mode != "disabled" and self.items:
            index = self.items.index(self.variable.get()) if self.variable.get() in self.items else 0
            self.choose(self.items[max(0,min(len(self.items)-1,index+direction))])
        return "break"

    def close_popup(self):
        popup, self.popup = self.popup, None
        top = self.winfo_toplevel()
        for sequence, token in self.popup_bindings:
            try:
                top.unbind(sequence, token)
            except tk.TclError:
                pass
        self.popup_bindings.clear()
        if popup is not None:
            try:
                popup.destroy()
            except tk.TclError:
                pass

    def open_popup(self):
        if self.mode == "disabled" or not self.items:
            return "break"
        if self.popup is not None:
            self.close_popup()
            return "break"
        self.focus_set()
        top = self.winfo_toplevel()
        previous = getattr(top, "_piano_dropdown", None)
        if previous is not None:
            previous.close_popup()
        top._piano_dropdown = self
        # Keep the menu inside the existing window. A separate transparent
        # toplevel plus a mouse grab can hide a menu or block the main UI,
        # especially with maximized/negative-coordinate monitor layouts.
        top.update_idletasks()
        width = min(top.winfo_width()-16, max(self.winfo_width(),
            min(480,max(self.font_metrics.measure(item) for item in self.items)+48)))
        height = min(10, len(self.items))*34+16
        field_x = self.winfo_rootx()-top.winfo_rootx()
        field_y = self.winfo_rooty()-top.winfo_rooty()
        x = max(8, min(field_x, top.winfo_width()-width-8))
        below = top.winfo_height()-(field_y+self.winfo_height()+5)-8
        above = field_y-13
        if below >= height or below >= above:
            height = min(height, max(50, below))
            y = field_y+self.winfo_height()+5
        else:
            height = min(height, max(50, above))
            y = field_y-height-5
        y = max(8, min(y, top.winfo_height()-height-8))
        popup = self.popup = tk.Canvas(top, background=top.cget("background"),
                                      highlightthickness=0, borderwidth=0)
        popup.place(x=x, y=y, width=width, height=height)
        popup.tk.call("raise", str(popup))
        surface = popup
        surface.image = rounded_surface(surface, width, height, 12, "#ffffff", "#d4dce6")
        surface.create_image(0, 0, image=surface.image, anchor="nw")
        holder = tk.Frame(surface, background="#ffffff")
        surface.create_window(8, 8, window=holder, anchor="nw", width=width-16, height=height-16)
        canvas = tk.Canvas(holder, background="#ffffff", highlightthickness=0)
        needs_scroll = len(self.items)*34 > height-16
        if needs_scroll:
            bar = BallScrollbar(holder, canvas.yview, "#ffffff")
            bar.pack(side="right", fill="y")
            canvas.configure(yscrollcommand=bar.set)
        canvas.pack(fill="both", expand=True)
        content = tk.Frame(canvas, background="#ffffff")
        window = canvas.create_window(0, 0, window=content, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(window, width=e.width))
        content.bind("<Configure>", lambda _: canvas.configure(scrollregion=canvas.bbox("all")))
        def scroll(event):
            if needs_scroll:
                canvas.yview_scroll(-int(event.delta/120), "units")
            return "break"
        canvas.bind("<MouseWheel>", scroll)
        for item in self.items:
            button = RoundedButton(content, item, lambda value=item: self.choose(value),
                background="#edf2fc" if item == self.variable.get() else "#ffffff",
                foreground="#1d2025", activebackground="#edf2fc", activeforeground="#1d2025",
                font=self.font, anchor="w", height=32, padx=12, radius=7)
            button.pack(fill="x", pady=1)
            button.bind("<MouseWheel>", scroll)
        def outside(event):
            widget = event.widget
            while widget is not None:
                if widget is self or widget is popup:
                    return
                widget = getattr(widget, "master", None)
            if self.popup is popup:
                self.close_popup()
        def window_changed(event):
            if event.widget is top and self.popup is popup:
                self.close_popup()
        self.popup_bindings = [
            ("<Button-1>", top.bind("<Button-1>", outside, add="+")),
            ("<Escape>", top.bind("<Escape>", lambda _: self.close_popup(), add="+")),
            ("<Configure>", top.bind("<Configure>", window_changed, add="+"))]
        popup.bind("<Escape>", lambda _: self.close_popup())
        popup.bind("<Up>", lambda _: self.step(-1))
        popup.bind("<Down>", lambda _: self.step(1))
        popup.update_idletasks()
        popup.focus_set()
        return "break"

    def draw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 5 or height < 5:
            return
        disabled = self.mode == "disabled"
        border = "#a8bde7" if self.focus_get() == self and not disabled else "#d5dde6"
        self.image = rounded_surface(self, width, height, 10, "#f0f3f6" if disabled else "#ffffff", border)
        self.create_image(0, 0, image=self.image, anchor="nw")
        text = self.variable.get()
        available = max(1, width-43)
        while text and self.font_metrics.measure(text) > available:
            text = text[:-2] + "…" if len(text)>2 else ""
        foreground = "#a3acb7" if disabled else "#243343"
        self.create_text(12, height/2, text=text, fill=foreground, font=self.font, anchor="w")
        self.create_line(width-23, height/2-2, width-19, height/2+2, width-15, height/2-2,
                         fill=foreground, width=1.5, capstyle="round", joinstyle="round")


class RoundedToggle(tk.Canvas):
    def __init__(self, parent, text, variable, command=None):
        self.text, self.variable, self.command = text, variable, command
        self.mode, self.image = "normal", None
        self.font = ("Microsoft YaHei UI", 9)
        width = tkfont.Font(font=self.font).measure(text)+48
        super().__init__(parent, background=parent.cget("background"), width=width, height=28,
                         highlightthickness=0, borderwidth=0, cursor="hand2", takefocus=1)
        self.variable.trace_add("write", lambda *_: self.draw())
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Button-1>", lambda _: self.invoke())
        self.bind("<space>", lambda _: self.invoke())
        self.bind("<Return>", lambda _: self.invoke())
        self.bind("<FocusIn>", lambda _: self.draw())
        self.bind("<FocusOut>", lambda _: self.draw())

    def configure(self, cnf=None, **kwargs):
        if isinstance(cnf, dict):
            kwargs = dict(cnf, **kwargs)
        if "state" in kwargs:
            self.mode = kwargs.pop("state")
        if kwargs:
            super().configure(**kwargs)
        self.draw()

    config = configure

    def instate(self, specs):
        return all((self.mode == "disabled") if s == "disabled" else (self.mode != "disabled")
                   if s == "!disabled" else self.variable.get() if s == "selected" else not self.variable.get()
                   for s in specs)

    def invoke(self):
        if self.mode != "disabled":
            self.focus_set()
            self.variable.set(not self.variable.get())
            if self.command:
                self.command()
        return "break"

    def draw(self):
        self.delete("all")
        disabled = self.mode == "disabled"
        selected = self.variable.get()
        bitmap = Image.new("RGBA", (102, 66))
        draw = ImageDraw.Draw(bitmap)
        fill = "#345fc0" if selected and not disabled else "#d0d8e3" if not disabled else "#e2e6ed"
        draw.rounded_rectangle((1, 7, 100, 61), radius=27, fill=fill,
                               outline="#96b1e8" if self.focus_get() == self and not disabled else None, width=3)
        left = 49 if selected else 8
        draw.ellipse((left, 14, left+42, 56), fill="#ffffff")
        self.image = ImageTk.PhotoImage(bitmap.resize((34, 22), Image.Resampling.LANCZOS), master=self)
        self.create_image(0, 3, image=self.image, anchor="nw")
        self.create_text(43, 14, text=self.text, font=self.font, anchor="w",
                         fill="#a3acb7" if disabled else "#435364")


def round_main_window(root):
    """Ask Windows 11 DWM for rounded corners, preserving native window controls."""
    if os.name != "nt":
        return False
    try:
        root.update_idletasks()
        user = ctypes.WinDLL("user32")
        user.GetAncestor.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        user.GetAncestor.restype = ctypes.c_void_p
        hwnd = user.GetAncestor(root.winfo_id(), 2)
        dwm = ctypes.WinDLL("dwmapi")
        dwm.DwmSetWindowAttribute.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        preference = ctypes.c_int(2)
        result = dwm.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(preference), ctypes.sizeof(preference))
        # Dark title bar matches the approved piano-black sidebar.
        dark = ctypes.c_int(1)
        dwm.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark), ctypes.sizeof(dark))
        return result == 0
    except (AttributeError, OSError):
        return False


class RoundedButton(tk.Canvas):
    def __init__(self, parent, text, command, background="#e9edf3", foreground="#1d2025",
                 activebackground="#dce3ed", activeforeground=None, font=("Microsoft YaHei UI", 11, "bold"),
                 radius=10, padx=16, pady=10, width=None, height=None, anchor="center",
                 wraplength=0, state="normal"):
        self.options = dict(text=text, command=command, background=background, foreground=foreground,
                            activebackground=activebackground, activeforeground=activeforeground or foreground,
                            font=font, padx=padx, pady=pady, state=state)
        self.radius, self.text_anchor, self.wraplength = radius, anchor, wraplength
        self.fixed_width, self.fixed_height = width, height
        self.hover = self.pressed = self.focused = False
        self.image = None
        super().__init__(parent, background=parent.cget("background"), borderwidth=0, highlightthickness=0,
                         cursor="hand2", takefocus=1)
        self.measure()
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Enter>", lambda _: self.change_hover(True))
        self.bind("<Leave>", lambda _: self.change_hover(False))
        self.bind("<ButtonPress-1>", self.press)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Key-space>", lambda _: self.invoke())
        self.bind("<Return>", lambda _: self.invoke())
        self.bind("<FocusIn>", lambda _: self.change_focus(True))
        self.bind("<FocusOut>", lambda _: self.change_focus(False))

    def measure(self):
        font = tkfont.Font(font=self.options["font"])
        lines = self.options["text"].split("\n")
        width = self.fixed_width or max(50, max(font.measure(line) for line in lines) + 2*self.options["padx"])
        height = self.fixed_height or len(lines)*font.metrics("linespace") + 2*self.options["pady"]
        super().configure(width=width, height=height)

    def configure(self, cnf=None, **kwargs):
        if isinstance(cnf, dict):
            kwargs = dict(cnf, **kwargs)
        elif cnf is not None:
            return super().configure(cnf, **kwargs)
        for alias, original in (("bg", "background"), ("fg", "foreground")):
            if alias in kwargs:
                kwargs[original] = kwargs.pop(alias)
        handled = {key: kwargs.pop(key) for key in list(kwargs) if key in self.options}
        self.options.update(handled)
        if kwargs:
            super().configure(**kwargs)
        if any(key in handled for key in ("text", "font", "padx", "pady")):
            self.measure()
        self.draw()

    config = configure

    def cget(self, key):
        key = {"bg": "background", "fg": "foreground"}.get(key, key)
        return self.options[key] if key in self.options else super().cget(key)

    def change_hover(self, hover):
        self.hover = hover
        if not hover:
            self.pressed = False
        self.draw()

    def change_focus(self, focused):
        self.focused = focused
        self.draw()

    def press(self, _):
        if self.options["state"] != "disabled":
            self.pressed = True
            self.focus_set()
            self.draw()

    def release(self, event):
        pressed, self.pressed = self.pressed, False
        self.draw()
        if pressed and 0 <= event.x < self.winfo_width() and 0 <= event.y < self.winfo_height():
            self.invoke()

    def invoke(self):
        if self.options["state"] != "disabled" and self.options["command"]:
            return self.options["command"]()

    def draw(self):
        self.delete("all")
        width, height = self.winfo_width(), self.winfo_height()
        if width < 2 or height < 2:
            return
        disabled = self.options["state"] == "disabled"
        fill = self.options["activebackground"] if (self.hover or self.pressed) and not disabled else self.options["background"]
        foreground = self.options["activeforeground"] if self.hover and not disabled else self.options["foreground"]
        if disabled:
            foreground = "#9199a3"
        bitmap = Image.new("RGBA", (width*3, height*3))
        draw = ImageDraw.Draw(bitmap)
        draw.rounded_rectangle((1, 1, width*3-2, height*3-2), radius=self.radius*3, fill=fill,
                               outline="#6e94e0" if self.focused and not disabled else None,
                               width=3)
        self.image = ImageTk.PhotoImage(bitmap.resize((width, height), Image.Resampling.LANCZOS), master=self)
        self.create_image(0, 0, image=self.image, anchor="nw")
        x = self.options["padx"] if self.text_anchor == "w" else width/2
        self.create_text(x, height/2, text=self.options["text"], fill=foreground, font=self.options["font"],
                         anchor=self.text_anchor, justify="left" if self.text_anchor == "w" else "center",
                         width=self.wraplength)


class BallScrollbar(tk.Canvas):
    """A white circular drag handle with the standard Tk scrollbar protocol."""
    def __init__(self, parent, command, background, dark=False):
        super().__init__(parent, width=18, background=background, highlightthickness=0,
                         borderwidth=0, cursor="hand2", takefocus=1)
        self.command = command
        self.dark = dark
        self.first, self.last = 0.0, 1.0
        self.drag_offset = 6.0
        self.dragging = False
        self.image = None
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Button-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<MouseWheel>", lambda e: self.command("scroll", -int(e.delta/120), "units"))
        self.bind("<Up>", lambda _: self.command("scroll", -1, "units"))
        self.bind("<Down>", lambda _: self.command("scroll", 1, "units"))
        self.bind("<Prior>", lambda _: self.command("scroll", -1, "pages"))
        self.bind("<Next>", lambda _: self.command("scroll", 1, "pages"))
        self.bind("<Home>", lambda _: self.command("moveto", 0))
        self.bind("<End>", lambda _: self.command("moveto", 1))
        self.bind("<FocusIn>", lambda _: self.draw())
        self.bind("<FocusOut>", lambda _: self.draw())

    def set(self, first, last):
        self.first = max(0, min(1, float(first)))
        self.last = max(self.first, min(1, float(last)))
        self.draw()

    def get(self):
        return self.first, self.last

    def geometry_for_thumb(self):
        diameter, padding = 12, 7
        travel = max(1, self.winfo_height()-2*padding-diameter)
        fraction = self.first/max(.000001, 1-(self.last-self.first))
        top = padding + travel*min(1, fraction)
        return top, travel, diameter, padding

    def press(self, event):
        self.focus_set()
        top, _, diameter, _ = self.geometry_for_thumb()
        self.dragging = True
        self.drag_offset = event.y-top if top <= event.y <= top+diameter else diameter/2
        self.drag(event)

    def drag(self, event):
        if not self.dragging or self.last-self.first >= .999999:
            return
        _, travel, _, padding = self.geometry_for_thumb()
        position = max(0, min(1, (event.y-self.drag_offset-padding)/travel))
        self.command("moveto", position*(1-(self.last-self.first)))

    def release(self, _):
        self.dragging = False
        self.draw()

    def draw(self):
        self.delete("all")
        if self.winfo_height() < 20 or self.last-self.first >= .999999:
            return
        top, _, diameter, _ = self.geometry_for_thumb()
        bitmap = Image.new("RGBA", (48, 48))
        draw = ImageDraw.Draw(bitmap)
        draw.ellipse((5, 8, 43, 46), fill="#12161c" if self.dark else "#d8e0e8")
        draw.ellipse((5, 3, 43, 41), fill="#ffffff",
                     outline="#82a5ef" if self.focus_get() == self else ("#e4e8ee" if self.dark else "#bcc8d4"),
                     width=2)
        self.image = ImageTk.PhotoImage(bitmap.resize((16, 16), Image.Resampling.LANCZOS), master=self)
        self.create_image(self.winfo_width()/2, top+diameter/2, image=self.image)


class SeekBar(tk.Canvas):
    """Pink played path, white drag ball, tenth-second seek preview."""
    def __init__(self, parent, preview, commit):
        super().__init__(parent, background=parent.cget("background"), height=34,
                         highlightthickness=0, borderwidth=0, cursor="hand2", takefocus=1)
        self.preview_callback, self.commit_callback = preview, commit
        self.duration, self.value = 1.0, 0.0
        self.dragging = self.hover = False
        self.enabled = True
        self.drag_origin = None
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Enter>", lambda _: self.set_hover(True))
        self.bind("<Leave>", lambda _: self.set_hover(False))
        self.bind("<Button-1>", self.press)
        self.bind("<B1-Motion>", self.drag)
        self.bind("<ButtonRelease-1>", self.release)
        self.bind("<Left>", lambda e: self.key_step(-.1 if e.state & 1 else -1))
        self.bind("<Right>", lambda e: self.key_step(.1 if e.state & 1 else 1))
        self.bind("<Home>", lambda _: self.key_seek(0))
        self.bind("<End>", lambda _: self.key_seek(self.duration))
        self.bind("<FocusIn>", lambda _: self.draw())
        self.bind("<FocusOut>", lambda _: self.draw())

    def configure(self, cnf=None, **kwargs):
        if isinstance(cnf, dict):
            kwargs = dict(cnf, **kwargs)
        if "state" in kwargs:
            self.enabled = kwargs.pop("state") != "disabled"
        if kwargs:
            super().configure(**kwargs)
        self.draw()

    config = configure

    def __setitem__(self, key, value):
        if key == "value":
            if not self.dragging:
                self.value = min(100, max(0, float(value)))
                self.draw()
        else:
            super().__setitem__(key, value)

    def __getitem__(self, key):
        return self.value if key == "value" else super().__getitem__(key)

    def set_duration(self, duration):
        self.duration = max(.001, float(duration))
        self.draw()

    def set_hover(self, hover):
        self.hover = hover
        self.draw()

    def press(self, event):
        if not self.enabled:
            return
        self.focus_set()
        self.dragging = True
        self.drag_origin = (event.x, self.value/100*self.duration)
        self.drag(event)

    def drag(self, event):
        if not self.dragging:
            return
        width = max(1, self.winfo_width()-20)
        if event.state & 1 and self.drag_origin:
            seconds = self.drag_origin[1] + (event.x-self.drag_origin[0])/width*self.duration/10
        else:
            seconds = (event.x-10)/width*self.duration
        seconds = max(0, min(self.duration, round(seconds, 1)))
        self.value = seconds/self.duration*100
        self.preview_callback(seconds)
        self.draw()

    def release(self, event):
        if not self.dragging:
            return
        self.drag(event)
        self.dragging = False
        self.commit_callback(self.value/100*self.duration)
        self.draw()

    def key_step(self, delta):
        return self.key_seek(self.value/100*self.duration+delta)

    def key_seek(self, seconds):
        if self.enabled:
            seconds = max(0, min(self.duration, round(seconds, 1)))
            self.value = seconds/self.duration*100
            self.preview_callback(seconds)
            self.commit_callback(seconds)
            self.draw()
        return "break"

    def draw(self):
        self.delete("all")
        width = self.winfo_width()
        if width < 22:
            return
        position = 10 + (width-20)*self.value/100
        color = "#FF8099" if self.enabled else "#c9ced6"
        self.create_line(10, 23, width-10, 23, fill="#e2e7ed", width=5, capstyle="round")
        self.create_line(10, 23, position, 23, fill=color, width=5, capstyle="round")
        self.create_oval(position-7, 16, position+7, 30, fill="#ffffff", outline=color, width=2)
        if self.dragging or self.hover or self.focus_get() == self:
            seconds = self.duration*self.value/100
            label = f"{int(seconds)//60}:{seconds%60:04.1f}"
            self.create_text(max(28, min(width-28, position)), 6, text=label, fill="#855261",
                             font=("Microsoft YaHei UI", 8))
