from __future__ import annotations

import json
import queue
import threading
import time
import traceback
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from .music import compile_plan, diagnostic_plan, load_library, note_name, seek_plan
from .player import perform
from .windows import Cancelled, FreePianoOutput, WindowsAPI, DEFAULT_EXE
from .layout import AUXILIARY, KeyboardMapCanvas
from .keymap import pitch_mapping
from .paths import RESOURCE_ROOT, user_root
from .library import LocalLibrary, atomic_json
from .chrome import RoundedButton, BallScrollbar, SeekBar, RoundedCombobox, RoundedToggle, round_main_window

ROOT = RESOURCE_ROOT
PAPER, WHITE, INK = "#f7f9fa", "#ffffff", "#1d2025"
TEAL, MUTED, LINE = "#345fc0", "#697680", "#dbe2e6"
SIDEBAR_ACTIVE = "#303b50"
FONT = "Microsoft YaHei UI"


def time_text(seconds):
    seconds = max(0, int(seconds))
    return f"{seconds // 60}:{seconds % 60:02d}"


class AccentScale(tk.Canvas):
    def __init__(self, parent, start, end, variable, command=None):
        super().__init__(parent, height=26, background=PAPER, highlightthickness=0,
                         cursor="hand2", takefocus=1)
        self.start, self.end = start, end
        self.variable, self.command = variable, command
        self.variable.trace_add("write", lambda *_: self.draw())
        self.bind("<Configure>", lambda _: self.draw())
        self.bind("<Button-1>", self.set_from_pointer)
        self.bind("<B1-Motion>", self.set_from_pointer)
        self.bind("<Left>", lambda _: self.step(-1))
        self.bind("<Right>", lambda _: self.step(1))

    def step(self, amount):
        if self.cget("state") != "disabled":
            self.set_value(self.variable.get() + amount)

    def set_from_pointer(self, event):
        if self.cget("state") == "disabled":
            return
        self.focus_set()
        width = max(1, self.winfo_width() - 16)
        self.set_value(self.start + (self.end - self.start) * (event.x - 8) / width)

    def set_value(self, value):
        self.variable.set(max(self.start, min(self.end, value)))
        if self.command:
            self.command(str(self.variable.get()))

    def draw(self):
        self.delete("all")
        width = self.winfo_width()
        if width < 20:
            return
        position = 8 + (width - 16) * (self.variable.get() - self.start) / (self.end - self.start)
        self.create_line(8, 13, width - 8, 13, fill="#d9e0e5", width=4, capstyle="round")
        self.create_line(8, 13, position, 13, fill=TEAL, width=4, capstyle="round")
        self.create_oval(position - 7, 6, position + 7, 20, fill=WHITE, outline=TEAL, width=2)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.user_root = user_root()
        self.local_library = LocalLibrary(self.user_root / "data/imported")
        self.library_error = None
        builtin_library = ROOT / "data/songs.json"
        if not builtin_library.is_file():
            builtin_library = ROOT / "data/public-songs.json"
        self.songs = load_library(builtin_library)
        try:
            self.songs.extend(self.local_library.load())
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.library_error = str(error)
        original_library = ROOT / "data/original-songs.json"
        self.original_songs = ({song["id"]: song for song in load_library(original_library)}
                               if original_library.is_file() else {})
        self.song = next((song for song in self.songs if song["id"] == "take-me-hand"), self.songs[0])
        self.events = queue.Queue()
        self.worker = None
        self.finish_pending = False
        self.stop_event = threading.Event()
        self.closing = False
        self.transport_started = None
        self.running_plan = None
        self.seek_seconds = 0.0
        self.playback_offset = 0.0
        self.playback_total = 1.0
        self.pending_seek_resume = None
        self.playback_error = None
        self.plan = None
        self.preview_after = None
        self.highlight_until = 0
        self.floating_keyboard = None
        self.floating_piano = None
        self.key_mapping = {}
        self.active_midis = set()
        self.song_buttons = {}
        self.section_lookup = {}
        self.settings = self.read_settings()
        self.root.report_callback_exception = self.report_callback_exception
        self.delay = tk.StringVar(value=str(self.settings.get("delay", 2)))
        self.speed = tk.DoubleVar(value=self.settings.get("speed", 95) if self.settings.get("library_revision") == "reference-v1" else 95)
        self.edition = tk.StringVar(value="网上参考谱")
        saved_exe = self.settings.get("freepiano_path", "")
        self.freepiano_path = tk.StringVar(value=saved_exe if saved_exe and Path(saved_exe).is_file() else str(DEFAULT_EXE))
        self.velocity = tk.DoubleVar(value=self.settings.get("velocity", 100))
        self.volume = tk.StringVar(value=str(self.settings.get("volume",100)))
        self.transpose = tk.StringVar(value=str(self.settings.get("transpose",0)))
        self.velocity_label = tk.StringVar(value="100%")
        self.pedal = tk.BooleanVar(value=self.settings.get("pedal", False))
        self.short_intro = tk.BooleanVar(value=self.settings.get("short_intro", True))
        self.melody_only = tk.BooleanVar(value=False)
        self.start_section = tk.StringVar(value="从头开始")
        self.status = tk.StringVar(value="选曲后直接开始，FreePiano 自动接收并播放。")
        self.section = tk.StringVar(value="准备就绪")
        self.direction = tk.StringVar(value="保留参考谱的双手声部与起音关系。")
        self.elapsed = tk.StringVar(value="0:00 / 0:00")
        self.duration_display = tk.StringVar(value="0:00")
        self.speed_label = tk.StringVar(value="100%")
        self.root.title("GPT 钢琴演奏 · FreePiano · 悬浮键盘版")
        self.root.configure(background=PAPER)
        width = min(1440, root.winfo_screenwidth() - 40)
        height = min(900, root.winfo_screenheight() - 70)
        self.root.geometry(f"{width}x{height}+{max(20, (root.winfo_screenwidth() - width) // 2)}+{max(25, (root.winfo_screenheight() - height) // 2)}")
        self.root.minsize(1100, 790)
        self.root.option_add("*Font", (FONT, 10))
        self.configure_style()
        self.build_ui()
        self.select_song(self.song)
        self.root.after(100, lambda: round_main_window(self.root))
        icon = ROOT / "assets/piano-ui.ico"
        if icon.is_file():
            self.root.iconbitmap(str(icon))
        if self.library_error:
            self.root.after(200, lambda: messagebox.showwarning("本地曲库未加载",
                "内置曲库仍可使用。本地文件已保留，请勿覆盖：\n" + self.library_error, parent=self.root))
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.root.after(45, self.poll)

    @staticmethod
    def read_settings():
        try:
            data = json.loads((user_root() / "data/settings.json").read_text(encoding="utf-8"))
            data["delay"] = max(2, min(15, int(data.get("delay", 2))))
            data["speed"] = max(60, min(115, float(data.get("speed", 100))))
            data["velocity"] = max(40, min(140, float(data.get("velocity",100))))
            data["volume"] = max(0, min(127, int(data.get("volume",100))))
            data["transpose"] = max(-12, min(12, int(data.get("transpose",0))))
            return data
        except (OSError, ValueError, TypeError):
            return {}

    def save_settings(self):
        data = dict(delay=int(self.delay.get()), speed=round(self.speed.get()),
                    short_intro=self.short_intro.get(), freepiano_path=self.freepiano_path.get(),
                    velocity=round(self.velocity.get()), volume=int(self.volume.get()),
                    transpose=int(self.transpose.get()), pedal=self.pedal.get(), library_revision="reference-v1")
        data["floating_keyboard"] = (self.floating_keyboard.export_settings() if self.floating_keyboard
                                     else self.settings.get("floating_keyboard", {}))
        data["floating_piano"] = (self.floating_piano.export_settings() if self.floating_piano
                                  else self.settings.get("floating_piano", {}))
        try:
            atomic_json(self.user_root / "data/settings.json", data)
        except OSError:
            pass

    def configure_style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TCombobox", padding=7, fieldbackground=WHITE, background=WHITE, foreground=INK,
                        bordercolor=LINE, lightcolor=LINE, darkcolor=LINE, arrowsize=13)
        style.map("TCombobox", fieldbackground=[("readonly", WHITE)], selectbackground=[("readonly", WHITE)],
                  selectforeground=[("readonly", INK)])
        style.configure("TCheckbutton", background=PAPER, foreground=INK, padding=0)
        style.map("TCheckbutton", background=[("active", PAPER)])
        style.configure("Piano.Horizontal.TProgressbar", troughcolor="#dde3e8", background=TEAL, borderwidth=0,
                        lightcolor=TEAL, darkcolor=TEAL)
        style.configure("Horizontal.TScale", background=PAPER, troughcolor=LINE, sliderlength=20)
        style.configure("Sidebar.Vertical.TScrollbar", background="#49515e", troughcolor=INK,
                        arrowcolor=WHITE, bordercolor=INK, lightcolor="#49515e", darkcolor="#49515e", width=11)
        style.configure("Main.Vertical.TScrollbar", background="#c7d0d7", troughcolor=PAPER,
                        arrowcolor="#64717b", bordercolor=PAPER, lightcolor="#c7d0d7", darkcolor="#c7d0d7", width=10)

    def label(self, parent, text="", size=10, color=INK, bold=False, background=PAPER, **kwargs):
        kwargs.setdefault("anchor", "w")
        return tk.Label(parent, text=text, font=(FONT, size, "bold" if bold else "normal"),
                        foreground=color, background=background, **kwargs)

    def button(self, parent, text, command, primary=False, **kwargs):
        return RoundedButton(parent, text=text, command=command, background=TEAL if primary else "#e9edf3",
                         foreground=WHITE if primary else INK, activebackground="#294fa8" if primary else "#e9edf3",
                         activeforeground=WHITE if primary else INK,
                         font=(FONT, 11, "bold"), padx=16, pady=10, **kwargs)

    def build_ui(self):
        sidebar = tk.Frame(self.root, background=INK, width=270)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        brand = tk.Frame(sidebar, background=INK)
        brand.pack(fill="x", padx=22, pady=(24, 25))
        mark = tk.Canvas(brand, width=34, height=34, background=WHITE, highlightthickness=0)
        mark.pack(side="left", padx=(0, 12))
        for x, h in ((5, 24), (11, 29), (18, 24), (25, 29)):
            mark.create_rectangle(x, 4, x + 5, h, fill=INK, outline=INK)
        title = tk.Frame(brand, background=INK)
        title.pack(side="left")
        self.label(title, "钢琴演奏", 16, WHITE, True, INK).pack(anchor="w")
        self.label(title, "GPT · FreePiano 演奏台", 8, "#aeb5bd", background=INK).pack(anchor="w")
        tk.Frame(sidebar, background="#373b42", height=1).pack(fill="x")
        library_head = tk.Frame(sidebar, background=INK)
        library_head.pack(fill="x", padx=22, pady=(17, 9))
        self.label(library_head, "曲库", 11, WHITE, True, INK).pack(side="left")
        self.library_count = tk.StringVar(value=f"{len(self.songs)} 首")
        self.label(library_head, textvariable=self.library_count, size=9, color="#9aa4af", background=INK).pack(side="right")
        import_area = tk.Frame(sidebar, background=INK)
        import_area.pack(fill="x", padx=18, pady=(0, 10))
        self.import_button = RoundedButton(import_area, "＋ 添加文件", self.choose_song_files,
            background=TEAL, foreground=WHITE, activebackground="#294fa8", height=36, font=(FONT, 10, "bold"))
        self.import_button.pack(fill="x")
        self.label(import_area, "MIDI / JSON · 支持多选", 8, "#9aa4af", background=INK).pack(anchor="w", pady=(6, 0))
        song_area = tk.Frame(sidebar, background=INK)
        song_area.pack(fill="both", expand=True)
        self.song_list = tk.Canvas(song_area, background=INK, highlightthickness=0, borderwidth=0)
        scrollbar = BallScrollbar(song_area, command=self.song_list.yview, background=INK, dark=True)
        self.library_scrollbar = scrollbar
        self.song_list.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right", fill="y")
        self.song_list.pack(side="left", fill="both", expand=True)
        list_content = tk.Frame(self.song_list, background=INK)
        self.list_content = list_content
        self.scroll_songs = lambda event: self.song_list.yview_scroll(-int(event.delta / 120), "units")
        list_window = self.song_list.create_window((0, 0), window=list_content, anchor="nw")
        list_content.bind("<Configure>", lambda _: self.song_list.configure(scrollregion=self.song_list.bbox("all")))
        self.song_list.bind("<Configure>", lambda event: self.song_list.itemconfigure(list_window, width=event.width))
        def scroll_songs(event):
            self.song_list.yview_scroll(-int(event.delta / 120), "units")
        self.song_list.bind("<MouseWheel>", scroll_songs)
        list_content.bind("<MouseWheel>", scroll_songs)
        self.render_song_list()
        tk.Frame(sidebar, background="#373b42", height=1).pack(fill="x")
        footer = tk.Frame(sidebar, background=INK)
        footer.pack(fill="x", padx=18, pady=12)
        RoundedButton(footer, "曲谱格式说明", self.open_format_guide, background="#2b3038", foreground="#cbd3dd",
                      activebackground="#3a414c", height=32, font=(FONT, 9)).pack(fill="x")

        main = tk.Frame(self.root, background=PAPER)
        main.pack(side="left", fill="both", expand=True)
        top = tk.Frame(main, background=WHITE, height=52)
        top.pack(side="top", fill="x")
        top.pack_propagate(False)
        self.label(top, "演奏台", 10, INK, True, WHITE).pack(side="left", padx=30)
        tk.Button(top, text="打开 FreePiano ↗", command=self.open_freepiano,
                  background=WHITE, foreground=TEAL, borderwidth=0, cursor="hand2", relief="flat").pack(side="right", padx=(0, 30))
        self.label(top, "当前输出  FreePiano", 9, MUTED, background=WHITE).pack(side="right")

        transport = tk.Frame(main, background=WHITE, padx=30, pady=10)
        transport.pack(side="bottom", fill="x")
        transport_head = tk.Frame(transport, background=WHITE)
        transport_head.pack(fill="x")
        self.label(transport_head, textvariable=self.section, size=10, color="#2d557e", bold=True, background=WHITE).pack(side="left")
        self.label(transport_head, textvariable=self.elapsed, size=9, color=MUTED, background=WHITE).pack(side="right")
        self.label(transport, textvariable=self.direction, size=8, color=MUTED, background=WHITE,
                   wraplength=850, justify="left").pack(anchor="w", pady=(1, 6))
        self.progress = SeekBar(transport, self.preview_seek, self.commit_seek)
        self.progress.pack(fill="x", pady=(0, 7))
        actions = tk.Frame(transport, background=WHITE)
        actions.pack(fill="x")
        self.start_button = self.button(actions, "", self.start, primary=True)
        self.start_button.pack(side="left", fill="x", expand=True, padx=(0, 9))
        self.test_button = self.button(actions, "力度试音", lambda: self.start(True))
        self.test_button.pack(side="left", padx=(0, 9))
        self.stop_button = self.button(actions, "停止", self.stop, state="disabled")
        self.stop_button.configure(foreground="#a34356")
        self.stop_button.pack(side="left")
        self.label(transport, textvariable=self.status, size=8, color=MUTED, background=WHITE,
                   wraplength=850, justify="left").pack(anchor="w", pady=(5, 0))

        content_area = tk.Frame(main, background=PAPER)
        content_area.pack(side="top", fill="both", expand=True)
        content_canvas = tk.Canvas(content_area, background=PAPER, highlightthickness=0)
        content_scrollbar = BallScrollbar(content_area, command=content_canvas.yview, background=PAPER)
        self.content_scrollbar = content_scrollbar
        content_canvas.configure(yscrollcommand=content_scrollbar.set)
        content_scrollbar.pack(side="right", fill="y")
        content_canvas.pack(side="left", fill="both", expand=True)
        content = tk.Frame(content_canvas, background=PAPER, padx=30, pady=10)
        content_window = content_canvas.create_window((0, 0), window=content, anchor="nw")
        def resize_content(event=None):
            if event and event.widget == content_canvas:
                content_canvas.itemconfigure(content_window, width=event.width)
            content_canvas.configure(scrollregion=content_canvas.bbox("all"))
            needs_scroll = content.winfo_height() > content_canvas.winfo_height()
            if needs_scroll and not content_scrollbar.winfo_manager():
                content_scrollbar.pack(side="right", fill="y")
            elif not needs_scroll and content_scrollbar.winfo_manager():
                content_scrollbar.pack_forget()
        content.bind("<Configure>", resize_content)
        content_canvas.bind("<Configure>", resize_content)
        def scroll_content(event):
            content_canvas.yview_scroll(-int(event.delta / 120), "units")
        content_canvas.bind("<MouseWheel>", scroll_content)
        content.bind("<MouseWheel>", scroll_content)
        heading = tk.Frame(content, background=PAPER)
        heading.pack(fill="x", pady=(0, 6))
        heading_left = tk.Frame(heading, background=PAPER)
        heading_left.pack(side="left", fill="x", expand=True)
        self.artist_label = self.label(heading_left, "", 9, MUTED)
        self.artist_label.pack(anchor="w")
        self.title_label = tk.Label(heading_left, text="", font=("Georgia", 26, "bold"),
                                    foreground=INK, background=PAPER, anchor="w")
        self.title_label.pack(anchor="w", pady=(1, 0))
        self.info_label = self.label(heading_left, "", 9, MUTED)
        self.info_label.pack(anchor="w", pady=(1, 0))
        self.label(heading, textvariable=self.duration_display, size=20, color=INK,
                   bold=True).pack(side="right", padx=(14, 0))
        tk.Frame(content, background=LINE, height=1).pack(fill="x")
        chips = tk.Frame(content, background=PAPER)
        chips.pack(fill="x", pady=10)
        self.label(chips, "曲谱版本", 9, MUTED).pack(side="left", padx=(0, 12))
        self.edition_box = RoundedCombobox(chips, textvariable=self.edition, values=["网上参考谱", "DeepSeek 原版对照"], state="readonly", width=20)
        self.edition_box.pack(side="left")
        self.edition_box.bind("<<ComboboxSelected>>", lambda _: self.select_song(self.song))
        self.reference_button = tk.Button(chips, text="查看参考谱 ↗", command=self.open_reference,
                                          background=PAPER, foreground=TEAL, borderwidth=0, cursor="hand2")
        self.reference_button.pack(side="right")
        stage_border = tk.Canvas(content, background=PAPER, highlightthickness=0, height=272)
        stage_border.pack(fill="x")
        stage = tk.Frame(stage_border, background="#24282e")
        stage_window = stage_border.create_window(0, 10, window=stage, anchor="nw")
        def resize_stage(event=None):
            width = stage_border.winfo_width()
            stage_border.itemconfigure(stage_window, width=max(1, width-20))
            stage_border.coords(stage_window, 10, 10)
            height = stage.winfo_reqheight() + 20
            if int(stage_border.cget("height")) != height:
                stage_border.configure(height=height)
            stage_border.delete("surface")
            stage_border.create_polygon(16, 0, width-16, 0, width, 0, width, 16, width, height-16,
                width, height, width-16, height, 16, height, 0, height, 0, height-16, 0, 16, 0, 0,
                smooth=True, splinesteps=24, fill="#24282e", outline="", tags="surface")
            stage_border.tag_lower("surface")
        stage_border.bind("<Configure>", resize_stage)
        stage.bind("<Configure>", resize_stage)
        stage_head = tk.Frame(stage, background="#24282e")
        stage_head.pack(fill="x", padx=15, pady=3)
        self.label(stage_head, "当前键位", 10, WHITE, True, "#24282e").pack(side="left")
        self.label(stage_head, "FreePiano 自动映射", 8, "#b8c2ce", background="#24282e").pack(side="left", padx=12)
        self.help_button = RoundedButton(stage_head, text="键位说明", command=self.show_help,
                                     background="#313842", foreground=WHITE, height=30, font=(FONT, 9), padx=10)
        self.help_button.pack(side="right", padx=(8, 0))
        self.piano_button = RoundedButton(stage_head, text="显示悬浮钢琴", command=self.toggle_floating_piano,
                                      background="#313842", foreground=WHITE, height=30, font=(FONT, 9), padx=10)
        self.piano_button.pack(side="right", padx=(8, 0))
        self.floating_button = RoundedButton(stage_head, text="显示悬浮键盘", command=self.toggle_floating_keyboard,
                                         background="#313842", foreground=WHITE, height=30, font=(FONT, 9), padx=10)
        self.floating_button.pack(side="right")
        self.piano = KeyboardMapCanvas(stage)
        self.piano.pack(fill="x", padx=15, pady=(0, 5))

        settings_head = tk.Frame(content, background=PAPER)
        settings_head.pack(fill="x", pady=(14, 7))
        self.label(settings_head, "演奏设置", 10, INK, True).pack(side="left")
        self.path_button = tk.Button(settings_head, text="FreePiano 路径…", command=self.choose_freepiano,
                                     background=PAPER, foreground=TEAL, borderwidth=0,
                                     cursor="hand2", relief="flat")
        self.path_button.pack(side="right")
        self.label(settings_head, "修改后下次演奏生效", 8, MUTED).pack(side="right", padx=(0, 16))
        tk.Frame(content, background=LINE, height=1).pack(fill="x")
        controls = tk.Frame(content, background=PAPER)
        controls.pack(fill="x", pady=(11, 9))
        controls.columnconfigure(0, weight=3)
        controls.columnconfigure(1, weight=3)
        controls.columnconfigure(2, weight=1)
        controls.columnconfigure(3, weight=1)
        velocity_control = tk.Frame(controls, background=PAPER)
        velocity_control.grid(row=0, column=0, sticky="ew", padx=(0, 20))
        self.label(velocity_control, "触键力度", 9, MUTED).pack(side="left")
        self.velocity_label.set(f"{round(self.velocity.get())}%")
        self.label(velocity_control, textvariable=self.velocity_label, size=9, color=TEAL, bold=True).pack(side="right")
        self.velocity_scale = AccentScale(controls, 40, 140, self.velocity,
                                          command=lambda _: self.velocity_label.set(f"{round(self.velocity.get())}%"))
        self.velocity_scale.grid(row=1, column=0, sticky="ew", padx=(0, 20))
        tempo_control = tk.Frame(controls, background=PAPER)
        tempo_control.grid(row=0, column=1, sticky="ew", padx=(0, 20))
        self.label(tempo_control, "演奏速度", 9, MUTED).pack(side="left")
        self.label(tempo_control, textvariable=self.speed_label, size=9, color=TEAL, bold=True).pack(side="right")
        self.speed_scale = AccentScale(controls, 60, 115, self.speed, command=self.defer_preview)
        self.speed_scale.grid(row=1, column=1, sticky="ew", padx=(0, 20))
        self.label(controls, "音量", 9, MUTED).grid(row=0, column=2, sticky="w", padx=(0, 10))
        self.volume_box = RoundedCombobox(controls, textvariable=self.volume, values=[0,40,60,80,100,110,127], width=6, state="readonly")
        self.volume_box.grid(row=1, column=2, sticky="ew", padx=(0, 10))
        self.label(controls, "移调", 9, MUTED).grid(row=0, column=3, sticky="w")
        self.transpose_box = RoundedCombobox(controls, textvariable=self.transpose, values=list(range(-12,13)), width=6, state="readonly")
        self.transpose_box.grid(row=1, column=3, sticky="ew")
        self.transpose_box.bind("<<ComboboxSelected>>", lambda _: self.refresh_preview())
        tk.Frame(content, background=LINE, height=1).pack(fill="x")
        toggles = tk.Frame(content, background=PAPER)
        toggles.pack(fill="x", pady=6)
        self.short_check = RoundedToggle(toggles, text="跳过已标记前奏", variable=self.short_intro, command=self.refresh_preview)
        self.short_check.pack(side="left", padx=(0, 20))
        self.melody_check = RoundedToggle(toggles, text="只弹旋律", variable=self.melody_only, command=self.refresh_preview)
        self.melody_check.pack(side="left", padx=(0, 20))
        self.pedal_check = RoundedToggle(toggles, text="自动换踏板", variable=self.pedal)
        self.pedal_check.pack(side="left")
        tk.Frame(content, background=LINE, height=1).pack(fill="x")
        cue = tk.Frame(content, background=PAPER)
        cue.pack(fill="x", pady=10)
        self.label(cue, "开始位置", 9, MUTED).pack(side="left", padx=(0, 12))
        self.section_box = RoundedCombobox(cue, textvariable=self.start_section, state="readonly")
        self.section_box.pack(side="left", fill="x", expand=True)
        self.section_box.bind("<<ComboboxSelected>>", lambda _: self.refresh_preview())
        self.label(cue, "开始前等待", 9, MUTED).pack(side="left", padx=(15, 10))
        self.delay_box = RoundedCombobox(cue, textvariable=self.delay, values=list(range(2, 16)), width=5, state="readonly")
        self.delay_box.pack(side="left")
        self.delay_box.bind("<<ComboboxSelected>>", lambda _: self.delay_changed())
        self.label(cue, "秒", 9, MUTED).pack(side="left", padx=(5, 0))
        self.delay_changed()

    def delay_changed(self):
        if not self.worker or not self.worker.is_alive():
            self.start_button.configure(text=f"▶  开始弹奏  ·  {self.delay.get()} 秒后开始")

    def toggle_floating_keyboard(self):
        if self.floating_keyboard is None:
            try:
                from .floating_keyboard import FloatingKeyboard
                self.floating_keyboard = FloatingKeyboard(
                    self.root, self.settings.get("floating_keyboard"),
                    on_change=self.save_settings,
                    on_visibility=lambda visible: self.floating_button.configure(
                        text="隐藏悬浮键盘" if visible else "显示悬浮键盘"))
            except (ImportError, OSError, RuntimeError) as error:
                messagebox.showinfo("悬浮键盘", f"无法打开悬浮键盘：{error}\n绘制需要 Pillow，主程序仍可正常演奏。", parent=self.root)
                return
        floating = self.floating_keyboard
        if floating.visible:
            floating.hide()
        else:
            floating.set_mapping(self.key_mapping)
            floating.set_active(self.active_midis)
            floating.show()

    def toggle_floating_piano(self):
        if self.floating_piano is None:
            try:
                from .floating_piano import FloatingPiano
                self.floating_piano = FloatingPiano(
                    self.root, self.settings.get("floating_piano"),
                    on_change=self.save_settings,
                    on_visibility=lambda visible: self.piano_button.configure(
                        text="隐藏悬浮钢琴" if visible else "显示悬浮钢琴"))
            except (ImportError, OSError, RuntimeError) as error:
                messagebox.showinfo("悬浮钢琴", f"无法打开悬浮钢琴：{error}\n绘制需要 Pillow，主程序仍可正常演奏。", parent=self.root)
                return
        piano = self.floating_piano
        if piano.visible:
            piano.hide()
        else:
            piano.set_active(self.active_midis)
            piano.show()

    def set_key_mapping(self, mapping):
        self.key_mapping = dict(mapping)
        self.piano.set_mapping(mapping)
        if self.floating_keyboard:
            self.floating_keyboard.set_mapping(mapping)

    def set_active_keys(self, midis=()):
        active = set(midis)
        if active != self.active_midis:
            self.active_midis = active
            self.piano.set_active(active)
            if self.floating_keyboard:
                self.floating_keyboard.set_active(active)
            if self.floating_piano:
                self.floating_piano.set_active(active)

    def select_song(self, song):
        if self.worker and self.worker.is_alive():
            return
        self.song = song
        for identity, button in self.song_buttons.items():
            button.configure(background=SIDEBAR_ACTIVE if identity == song["id"] else INK)
        self.title_label.configure(text=song["title"])
        author = song["source"].get("author")
        self.artist_label.configure(text=f"谱源 · {author}" if author else song.get("subtitle", ""))
        has_original = song.get("originalId", song["id"]) in self.original_songs
        reference_edition = song.get("edition", "网上参考谱")
        editions = [reference_edition, "DeepSeek 原版对照"] if has_original else [reference_edition]
        if self.edition.get() not in editions:
            self.edition.set(reference_edition)
        self.edition_box.configure(values=editions)
        active = self.active_song()
        if not active.get("shortIntroBeat"):
            self.short_intro.set(False)
        self.short_check.configure(state="normal" if active.get("shortIntroBeat") else "disabled")
        self.melody_only.set(False)
        self.melody_check.configure(state="normal" if active.get("melodyAvailable") else "disabled")
        self.reference_button.configure(state="normal" if self.edition.get() == reference_edition and song["source"].get("url") else "disabled",
                                        text="原创作品" if song["source"].get("original") else "查看谱源 ↗")
        self.section_lookup = {"从头开始": None}
        for section in active["sections"]:
            self.section_lookup[section["name"]] = section["beat"]
        self.start_section.set("从头开始")
        self.section_box.configure(values=list(self.section_lookup))
        self.section.set("准备就绪")
        self.direction.set(active.get("arrangement", "保留参考谱的双手声部与起音关系。"))
        self.refresh_preview()

    def render_song_list(self):
        for child in self.list_content.winfo_children():
            child.destroy()
        self.song_buttons.clear()
        for song in sorted(self.songs, key=lambda s: s["id"] != "take-me-hand"):
            title = song["title"] if song["id"] != "lawrence-high" else "圣诞快乐，\n劳伦斯先生"
            descriptions = {"take-me-hand": "演奏转录 · 保留分解和弦", "haruhikage": "原版旋律 · 轻和弦",
                "lawrence-high": "高音开头 · 完整和弦", "uchiage-hanabi": "完整钢琴独奏 · 和弦版",
                "mitsuha-theme": "完整钢琴独奏 · 双手", "cry-for-me": "Michita / Ami · 完整双手",
                "kizuna": "miu-clips · 八度旋律 / 抒情三版", "one-last-kiss": "宇多田光 · 完整钢琴独奏",
                "kokoronashi": "心做 · 完整钢琴独奏", "call-of-silence": "进击的巨人 · 双手独奏",
                "window-lights": "为 Yuzu 原创 · 约1:20"}
            subtitle = song.get("listSubtitle", descriptions.get(song["id"], "完整钢琴独奏"))
            button = RoundedButton(self.list_content, title + "\n" + subtitle,
                lambda s=song: self.select_song(s), background=SIDEBAR_ACTIVE if song["id"] == self.song["id"] else INK,
                foreground=WHITE, activebackground=SIDEBAR_ACTIVE, activeforeground=WHITE,
                font=(FONT, 10), padx=13, pady=9, height=74 if "\n" in title else 62,
                anchor="w", wraplength=214, radius=10)
            button.pack(fill="x", padx=11, pady=2)
            button.bind("<MouseWheel>", self.scroll_songs)
            self.song_buttons[song["id"]] = button
        self.library_count.set(f"{len(self.songs)} 首")

    def open_format_guide(self):
        title = "曲谱格式说明"
        guide = ROOT / "曲谱文件编写说明.txt"
        try:
            contents = guide.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as error:
            messagebox.showerror(title, f"无法读取曲谱说明文件。\n\n{error}", parent=self.root)
            return

        dialog = tk.Toplevel(self.root)
        dialog.title(title)
        dialog.transient(self.root)
        dialog.configure(bg=PAPER)

        viewer = ScrolledText(dialog, width=72, height=24, wrap="word",
                              font=(FONT, 11), bg=WHITE, fg=INK,
                              padx=16, pady=12, relief="flat")
        viewer.insert("1.0", contents)
        viewer.configure(state="disabled")
        viewer.pack(padx=16, pady=(16, 0), fill="both", expand=True)
        self.button(dialog, "关闭", dialog.destroy).pack(anchor="e", padx=16, pady=12)
        dialog.bind("<Escape>", lambda _: dialog.destroy())
        viewer.focus_set()
        return dialog

    def choose_song_files(self):
        if self.worker and self.worker.is_alive():
            return
        files = filedialog.askopenfilenames(parent=self.root, title="添加 MIDI / JSON 曲谱（可多选）",
            filetypes=[("可弹奏曲谱", "*.mid *.midi *.json"), ("MIDI 曲谱", "*.mid *.midi"),
                       ("JSON 曲谱", "*.json")])
        if files:
            self.import_song_files(files)

    def import_song_files(self, files):
        if self.worker and self.worker.is_alive():
            return
        if self.library_error:
            messagebox.showwarning("请先恢复本地曲库", self.library_error, parent=self.root)
            return
        self.import_button.configure(state="disabled")
        self.status.set("正在校验曲谱并保存本地副本…")
        def work():
            added, warnings, errors = [], [], []
            for file in files:
                try:
                    songs, notices = self.local_library.import_file(file)
                    added.extend(songs)
                    warnings.extend(f"{Path(file).name}：{notice}" for notice in notices)
                except Exception as error:
                    errors.append(f"{Path(file).name}：{error}")
            self.events.put(("imported", (added, warnings, errors)))
        self.worker = threading.Thread(target=work, name="PianoImport", daemon=True)
        self.busy(True)
        self.progress.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        self.worker.start()

    def active_song(self):
        original_id = self.song.get("originalId", self.song["id"])
        return self.original_songs.get(original_id, self.song) if self.edition.get() == "DeepSeek 原版对照" else self.song

    def choose_freepiano(self):
        current_exe = Path(self.freepiano_path.get())
        initial_dir = current_exe.parent if current_exe.is_file() else Path.home()
        path = filedialog.askopenfilename(parent=self.root, title="选择 FreePiano 程序",
            initialdir=str(initial_dir), filetypes=[("FreePiano", "freepiano.exe")])
        if not path:
            return
        executable = Path(path)
        if executable.name.lower() != "freepiano.exe" or not executable.is_file():
            messagebox.showerror("FreePiano 路径", "请选择解压后目录中的 freepiano.exe。", parent=self.root)
            return
        self.freepiano_path.set(str(executable.resolve()))
        self.save_settings()
        self.status.set(f"已选择 {executable}")

    def open_freepiano(self):
        import subprocess
        path = Path(self.freepiano_path.get())
        if not path.is_file():
            messagebox.showinfo("FreePiano", "请在演奏设置中点击「FreePiano 路径…」，选择 freepiano.exe。",
                                parent=self.root)
            return
        try:
            api = WindowsAPI()
            if not api.find(path.resolve()):
                subprocess.Popen([str(path)], cwd=str(path.parent))
            self.status.set("FreePiano 已打开；开始演奏会自动导入乐曲。")
        except Exception as error:
            messagebox.showinfo("FreePiano", str(error), parent=self.root)

    def show_help(self):
        dialog = tk.Toplevel(self.root)
        dialog.title("FreePiano · 完整键位与功能")
        dialog.configure(bg=PAPER)
        dialog.transient(self.root)
        left = tk.Frame(dialog,bg=PAPER,padx=20,pady=20)
        left.pack(side="left",fill="both",expand=True)
        self.label(left,"手弹与自动演奏",16,bold=True).pack(anchor="w",pady=(0,14))
        self.label(left,
            "图示对应默认 freepiano.map、C调、八度0；Q=C4，A=C3，Z=C2，1=C5。\n"
            "上方键位图显示当前曲目的实际自动演奏映射；按键会在 FreePiano 窗口高亮。\n\n"
            "F1/F2：切换键盘分组；F3/F4：升降调号。\n"
            "F5/F6：输入通道0八度；F7/F8：输入通道1八度。\n"
            "F9/F10：通道0力度；F11/F12：通道1力度。\n"
            "PrintScreen：播放；ScrollLock：录音；Pause：停止。\n"
            "Esc：按住释放默认延音，松开恢复。\n\n"
            "这些是手弹功能。自动播放的逐音力度、音量(CC7)、移调和踏板(CC64)\n"
            "由本界面逐音写入 FreePiano 脚本；100%力度保留原谱强弱，统一力度谱使用稳定的中等触键。\n"
            "力度影响采样音色，音量控制 FreePiano 主音量。踏板开启时会自动换踏板。\n"
            "使用 FreePiano 当前选中的 SF2 / VST 音源；已安装 Salamander Grand Piano。\n"
            "演奏时 FreePiano 会被置于前台；播放时请用本界面停止。",
            size=10,justify="left").pack(anchor="w")
        right = tk.Frame(dialog,bg=WHITE,padx=18,pady=20)
        right.pack(side="right",fill="y")
        self.label(right,"导航与数字键盘 · 通道1",12,bold=True,background=WHITE).pack(anchor="w",pady=(0,12))
        for row in AUXILIARY:
            self.label(right,"    ".join(f"{key}={note_name(pitch)}" for key,pitch in row),
                       size=9,background=WHITE).pack(anchor="w",pady=7)
        self.button(left,"知道了",dialog.destroy).pack(anchor="w",pady=(18,0))

    def open_reference(self):
        url = self.song["source"].get("url")
        if url:
            webbrowser.open(url)

    def defer_preview(self, _=None):
        self.speed_label.set(f"{round(self.speed.get())}%")
        if self.preview_after:
            self.root.after_cancel(self.preview_after)
        self.preview_after = self.root.after(110, self.refresh_preview)

    def refresh_preview(self):
        self.preview_after = None
        if self.worker and self.worker.is_alive():
            return
        self.plan = compile_plan(self.active_song(), round(self.speed.get()) / 100, self.short_intro.get(),
                                 self.section_lookup.get(self.start_section.get()), self.melody_only.get())
        self.set_key_mapping(pitch_mapping(self.plan, int(self.transpose.get())))
        self.speed_label.set(f"{round(self.speed.get())}%")
        self.seek_seconds = 0.0
        self.progress.set_duration(self.plan.duration)
        self.progress["value"] = 0
        self.elapsed.set(f"0:00 / {time_text(self.plan.duration)}")
        self.duration_display.set(time_text(self.plan.duration))
        self.info_label.configure(text=f"{self.plan.stats['notes']} 个音符  /  完整声部" if not self.melody_only.get()
                                  else f"{self.plan.stats['notes']} 个音符  /  纯旋律")
        self.set_active_keys()

    def preview_seek(self, seconds):
        self.elapsed.set(f"{int(seconds)//60}:{seconds%60:04.1f} / {time_text(self.plan.duration)}")

    def commit_seek(self, seconds):
        if not self.plan or self.closing:
            return
        self.seek_seconds = max(0, min(self.plan.duration, seconds))
        self.preview_seek(self.seek_seconds)
        if self.worker is not None:
            if self.worker.name != "PianoPerformance" or not self.running_plan or self.running_plan.song_id == "diagnostic":
                return
            self.pending_seek_resume = self.seek_seconds
            self.transport_started = None
            self.stop_event.set()
            self.status.set("正在松开琴键并跳转到所选位置…")
        else:
            self.status.set(f"已定位到 {time_text(self.seek_seconds)}，点击开始从这里弹奏；按住 Shift 拖动可细调。")

    def resume_after_seek(self):
        if self.pending_seek_resume is None or self.closing:
            return
        self.seek_seconds = self.pending_seek_resume
        self.pending_seek_resume = None
        self.start(resume=True)

    def busy(self, value):
        state = "disabled" if value else "normal"
        for button in self.song_buttons.values():
            button.configure(state=state)
        for control in (self.start_button, self.test_button, self.speed_scale, self.melody_check, self.pedal_check, self.velocity_scale, self.path_button, self.import_button):
            control.configure(state=state)
        for combo in (self.delay_box, self.volume_box, self.transpose_box, self.section_box, self.edition_box):
            combo.configure(state="disabled" if value else "readonly")
        self.short_check.configure(state="disabled" if value or not self.active_song().get("shortIntroBeat") else "normal")
        self.melody_check.configure(state="disabled" if value or not self.active_song().get("melodyAvailable") else "normal")
        self.reference_button.configure(state="disabled" if value or self.edition.get() == "DeepSeek 原版对照" or not self.song["source"].get("url") else "normal")
        self.stop_button.configure(state="normal" if value else "disabled")
        if not value:
            self.delay_changed()

    def start(self, diagnostic=False, resume=False):
        if self.worker and self.worker.is_alive():
            self.status.set("上一首仍在演奏或收尾，请先停止或等待收尾完成。")
            return
        position = self.seek_seconds
        if self.preview_after:
            self.root.after_cancel(self.preview_after)
            self.preview_after = None
        self.refresh_preview()
        self.seek_seconds = min(position, self.plan.duration) if not diagnostic else 0
        if not diagnostic and self.seek_seconds >= self.plan.duration:
            self.progress["value"] = 100
            self.preview_seek(self.plan.duration)
            self.status.set("已到曲目结尾，请向左拖动进度条重新选择位置。")
            return
        self.save_settings()
        self.running_plan = diagnostic_plan() if diagnostic else seek_plan(self.plan, self.seek_seconds)
        self.playback_offset = 0 if diagnostic else self.seek_seconds
        self.playback_total = self.running_plan.duration if diagnostic else self.plan.duration
        self.progress.set_duration(self.playback_total)
        self.set_key_mapping(pitch_mapping(self.running_plan, int(self.transpose.get())))
        delay = int(self.delay.get())
        mode = "FreePiano 模拟键盘"
        exe = self.freepiano_path.get()
        options = dict(velocity=round(self.velocity.get()), volume=int(self.volume.get()),
                       transpose=int(self.transpose.get()), pedal=self.pedal.get())
        edition, speed_percent = self.edition.get(), round(self.speed.get())
        self.stop_event = threading.Event()
        stop_event, plan = self.stop_event, self.running_plan
        self.finish_pending = False
        self.playback_error = None
        self.transport_started = None
        self.progress["value"] = 100*self.playback_offset/self.playback_total
        self.start_button.configure(text="准备演奏…")
        self.busy(True)
        self.progress.configure(state="disabled" if diagnostic else "normal")

        def work():
            output = None
            result = {"song": plan.song_id, "output": mode, "delay_seconds": delay,
                      "edition": edition, "speed_percent": speed_percent,
                      "performance_options": options,
                      "planned_notes": sum(len(a.tones) for a in plan.attacks), "status": "running"}
            try:
                api = WindowsAPI()
                def make_output():
                    nonlocal output
                    output = FreePianoOutput(stop_event, exe, api)
                    return output
                result["rendered_notes"] = perform(plan, delay,
                    make_output, stop_event,
                    lambda tag, data: self.events.put((tag, data)), api.interrupted, resume=resume, **options)
                result["status"] = "completed"
                self.events.put(("done", "演奏完成。可以换一首，或从关键乐句再听一次。"))
            except Cancelled:
                result["status"] = "cancelled"
                self.events.put(("done", "已停止。再次开始将从你选的位置演奏。"))
            except Exception as error:
                result.update(status="error", error=str(error), traceback=traceback.format_exc())
                self.events.put(("error", str(error)))
            finally:
                if output is not None and output.map_path is not None:
                    result["mapping_path"] = str(output.map_path)
                try:
                    (self.user_root / "artifacts/latest-run.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
                except OSError:
                    pass
                self.events.put(("idle", None))
        self.worker = threading.Thread(target=work, name="PianoPerformance", daemon=True)
        self.worker.start()

    def stop(self):
        self.pending_seek_resume = None
        self.stop_event.set()

    def poll(self):
        # A failed UI callback must not permanently stop transport polling.
        try:
            self.poll_events()
        finally:
            if not self.closing or (self.worker and self.worker.is_alive()):
                self.root.after(20, self.poll)

    def report_callback_exception(self, exc_type, error, tb):
        self.stop_event.set()
        detail = ''.join(traceback.format_exception(exc_type, error, tb))
        try:
            (self.user_root / "artifacts").mkdir(exist_ok=True)
            (self.user_root / "artifacts/ui-error.txt").write_text(detail, encoding="utf-8")
        except OSError:
            pass
        self.status.set(f"操作未完成：{error}")
        if not self.worker or not self.worker.is_alive():
            self.worker = None
            self.busy(False)
        messagebox.showinfo("GPT 钢琴演奏", f"{error}\n\n详情已记录到 artifacts/ui-error.txt。", parent=self.root)

    def poll_events(self):
        if self.closing:
            if not self.worker or not self.worker.is_alive():
                self.root.destroy()
                return
            return
        keys_changed = None
        while True:
            try:
                tag, data = self.events.get_nowait()
            except queue.Empty:
                break
            if tag == "imported":
                added, warnings, errors = data
                self.songs.extend(added)
                self.render_song_list()
                self.finish_pending = True
                if added:
                    # The worker has no more file writes after posting this result.
                    self.song = added[0]
                    self.root.after(30, lambda song=added[0]: self.select_song(song))
                    self.song_list.yview_moveto(1)
                self.status.set(f"导入完成：新增 {len(added)} 首，{len(errors)} 个文件失败。")
                details = warnings + errors
                if details:
                    messagebox.showinfo("曲谱导入结果", f"新增 {len(added)} 首。\n\n" + "\n".join(details[:20]), parent=self.root)
            elif tag == "preparing":
                self.status.set("正在连接 FreePiano 并准备乐曲…首次加载大音源可能需要片刻。")
            elif tag == "countdown":
                self.status.set(f"{data} 秒后切到 FreePiano，再留 1 秒手动调音量和延音。")
                self.start_button.configure(text=f"{data} 秒后开始…")
                self.section.set("FreePiano 已连接")
                self.direction.set("点击停止 / 按 Pause 可以随时取消。")
            elif tag == "manual_setup":
                self.status.set("FreePiano 已就绪：留 1 秒手动调整音量和延音，随后开始弹奏。")
                self.start_button.configure(text="等待调节 · 1 秒…")
                self.section.set("手动调节音量 / 延音")
            elif tag == "switching":
                self.status.set("正在切换到 FreePiano 并加载演奏映射，请稍候。")
                self.start_button.configure(text="正在加载演奏映射…")
                self.section.set("正在准备 FreePiano")
            elif tag == "started":
                self.transport_started = data
                self.start_button.configure(text="正在弹奏…")
                self.status.set("FreePiano 模拟键盘输入中 · 演奏时会保持前台 · 点击停止 / Pause 结束。")
            elif tag == "progress":
                seconds, _, midis = data
                name, direction = self.running_plan.section_at(seconds)
                self.section.set(name)
                self.direction.set(direction)
            elif tag == "keys":
                keys_changed = tuple(m + int(self.transpose.get()) for m in data)
            elif tag in ("done", "error"):
                self.transport_started = None
                if self.pending_seek_resume is None:
                    self.status.set(data)
                keys_changed = ()
                if tag == "error":
                    self.pending_seek_resume = None
                    self.playback_error = data
                    self.section.set("演奏失败 · 正在收尾")
                elif data.startswith("演奏完成"):
                    self.progress["value"] = 100
                    self.elapsed.set(f"{time_text(self.playback_total)} / {time_text(self.playback_total)}")
            elif tag == "idle":
                self.finish_pending = True
        if keys_changed is not None:
            self.set_active_keys(keys_changed)
        # The worker posts idle just before returning. Wait for actual exit,
        # including file writes and FreePiano cleanup, before enabling Start.
        if self.finish_pending and (not self.worker or not self.worker.is_alive()):
            self.worker = None
            self.finish_pending = False
            self.busy(False)
            self.progress.configure(state="normal")
            if self.playback_error is not None:
                self.section.set("演奏失败 · 可以重试")
                self.direction.set("错误详情已记录到 artifacts/latest-run.json。")
            if self.running_plan and self.running_plan.song_id == "diagnostic":
                self.refresh_preview()
            if self.pending_seek_resume is not None:
                self.root.after_idle(self.resume_after_seek)
        if self.transport_started and not self.progress.dragging:
            elapsed = min(self.running_plan.duration, time.perf_counter() - self.transport_started)
            position = self.playback_offset+elapsed
            self.elapsed.set(f"{time_text(position)} / {time_text(self.playback_total)}")
            self.progress["value"] = 100 * position / self.playback_total

    def close(self):
        self.save_settings()
        if self.floating_keyboard:
            self.floating_keyboard.destroy()
        if self.floating_piano:
            self.floating_piano.destroy()
        self.closing = True
        self.pending_seek_resume = None
        self.stop_event.set()
        self.status.set("正在松开琴键并退出…")
