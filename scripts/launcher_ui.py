"""Native launcher view. The supervisor owns service state and never calls Tk from a worker thread."""

import os
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

ASSETS = Path(__file__).with_name("assets")
INK = "#162e29"
MUTED = "#50665f"
GREEN = "#176448"
PAPER = "#ffffff"
RULE = "#e0e9e4"
SOFT = "#f3f8f5"
RED = "#a53b2e"
CONTROLS = "play open copy check down up folder stop menu log retry back".split()
DESCRIPTIONS = {
    "Local edit": "Trim clips and make automatic cuts on this PC.",
    "Cloud drafts": "Choose an account or API key. You approve each request.",
    "Whisper + Qwen": "Auto montage on this PC. No API key needed.",
    "Local AI": "Use your own local AI server.",
    "Cloud AI": "Providers may receive your media and charge fees.",
}
OPTIONS = {
    "Local edit": ("Edit locally", "Trim, arrange and export without AI."),
    "Whisper + Qwen": ("On-device AI", "Whisper + Qwen on this PC. No API key needed."),
    "Cloud drafts": ("Cloud models", "GPT, Claude, Gemini and more. Sign in or use a key."),
}
BADGES = {
    "Stopped": ("#58655f", "#eef1ef"),
    "Starting": ("#836018", "#fff3d4"),
    "Ready": ("#126245", "#dcf6e8"),
    "Stopping": ("#836018", "#fff3d4"),
    "Needs attention": (RED, "#fcece8"),
}
STAGES = {
    "PostgreSQL": "Opening your project library…",
    "Storage": "Connecting to your media…",
    "API": "Preparing the editor…",
    "Worker": "Getting ready to export video…",
}


def create_window():
    if os.name == "nt":
        import ctypes

        ctypes.windll.user32.SetProcessDPIAware()
    root = tk.Tk()
    root.title("VMerger")
    root.resizable(False, False)
    root.configure(background=PAPER)
    return root


def asset(root, name):
    return tk.PhotoImage(master=root, data=(ASSETS / name).read_bytes(), format="png")


def scaled(source, size, offset=None):
    """Scale a square sprite or the full-width banner to the nearest supported DPI."""
    from math import gcd

    width = source.width()
    if offset is not None:
        width = source.height()
        tile = tk.PhotoImage(master=source.tk, width=width, height=width)
        source.tk.call(tile, "copy", source, "-from", offset * width, 0, (offset + 1) * width, width)
        source = tile
    factor = gcd(size, width)
    return source.zoom(size // factor).subsample(width // factor)


def rounded_tile(root, radius, fill, border, outer=PAPER):
    """Small stretchable rounded background for native ttk controls."""
    colors = [bytes.fromhex(c[1:]) for c in (outer, border, fill)]
    edge = 2 * radius + 1
    image = tk.PhotoImage(master=root, width=edge, height=edge)

    def pixel(x, y):
        dx, dy = abs(x - radius), abs(y - radius)
        dist = (dx * dx + dy * dy) ** 0.5
        level = min(2, max(0, radius + 0.5 - dist))
        i = min(1, int(level))
        a, b = colors[i : i + 2]
        return "#" + bytes(round(m + (n - m) * (level - i)) for m, n in zip(a, b)).hex()

    image.put([[pixel(x, y) for x in range(edge)] for y in range(edge)])
    return image


class LauncherView:
    def __init__(self, root, data, modes, components, launch, stop, copy, browser=None, models=None):
        self.root, self.data = root, data
        self.mode = tk.StringVar(root, value=next(iter(modes)))
        self.state = "Stopped"
        self.expanded = False
        self.copy_timer = None
        self.images = {}
        self.style = ttk.Style(root)
        self.style.theme_use("default")
        dpi = round(root.winfo_fpixels("1i") / 24)
        limit = min(root.winfo_screenheight() // 146, root.winfo_screenwidth() // 116)
        self.scale = max(1, min(12, dpi, limit) / 4)
        self.compact = root.winfo_screenheight() / self.scale < 700
        p = self.px
        self.body_width = p(400)
        self._styles()
        self._banner()

        self.body = body = tk.Frame(root, bg=PAPER)
        body.pack(fill="x", padx=p(24), pady=(p(20), p(16)))
        header = tk.Frame(body, bg=PAPER)
        header.pack(fill="x")
        self.eyebrow = self._label(header, "Editing mode", 21, INK, True)
        self.mode_button = self._button(header, "Advanced", "Link", "down", self._menu, compound="right")
        self.menu = tk.Menu(root, tearoff=False, font=self.font(14))
        choices = {
            "Local edit": "Local edit     ·     No models",
            "Whisper + Qwen": "Whisper + Qwen     ·     On this PC",
            "Cloud drafts": "Cloud drafts     ·     GPT, Claude, Gemini and more",
            "Local AI": "Local AI     ·     Custom server",
            "Cloud AI": "Cloud AI     ·     Configured providers",
        }
        for mode in modes:
            self.menu.add_radiobutton(
                label=choices[mode], value=mode, variable=self.mode, command=self._change_mode
            )
        self.mode_label = self._label(header, "", 22, INK, True, textvariable=self.mode)
        self.badge = ttk.Label(header, anchor="center", font=self.font(13, True), compound="left")
        self.chooser = tk.Frame(body, bg=PAPER)
        self.tiles = {}
        self._options()
        self.description = self._label(body, "", 14, wraplength=self.body_width, justify="left")
        self.description.pack(fill="x", pady=(p(3), p(16)))
        self.primary = self._button(body, "Start editing", "Primary", "play", launch)
        self.primary.pack(fill="x")
        self.progress = ttk.Progressbar(body, mode="indeterminate", style="Activity.Horizontal.TProgressbar")
        self.error_log = self._label(body, "", 12, wraplength=self.body_width, justify="left")
        self.secondary = tk.Frame(body, bg=PAPER)
        self.models = self._button(self.secondary, "AI models", "Browser", "menu", models)
        self.models.pack(side="left", fill="x", expand=True, padx=(0, p(4)))
        self.signin = self._button(self.secondary, "Open in browser", "Browser", "open", browser)
        self.signin.configure(image="")
        self.models.configure(image="")

        self._rule(root)
        footer = tk.Frame(root, bg=PAPER)
        footer.pack(fill="x", padx=p(14), pady=p(9))
        self.toggle = self._button(footer, "Service details", "Link", "down", self._toggle)
        self.toggle.pack(side="left")
        self.stop = self._button(footer, "Stop", "Stop", "stop", stop)
        self.folder = self._button(footer, "Data folder", "Link", "folder", self.open_folder)
        self.details = tk.Frame(root, bg=PAPER)
        self._rule(self.details)
        rows = tk.Frame(self.details, bg=PAPER)
        rows.pack(fill="x", padx=p(24), pady=p(8))
        rows.columnconfigure(0, weight=1)
        self.values = {}
        for i, name in enumerate(components):
            self._label(rows, name, 13).grid(row=i, column=0, sticky="w", pady=p(2))
            value = self._label(rows, "Stopped", 13, MUTED, True)
            value.grid(row=i, column=1, sticky="e")
            self.values[name] = value
        self.links = tk.Frame(self.details, bg=PAPER)
        self.links.pack(fill="x", padx=p(14), pady=(0, p(9)))
        self._button(self.links, "Open data folder", "Link", "folder", self.open_folder).pack(side="left")
        self._button(self.links, "View log", "Link", "log", self.open_log).pack(side="right")
        self.recovery = tk.Frame(self.details, bg=PAPER)
        self.copy = self._button(self.recovery, "Copy workspace key", "Link", "copy", copy)
        self.copy.pack(side="left")
        self.hint = self._label(self.recovery, "", 12, wraplength=p(204), justify="right")
        self.hint.pack(side="right")
        root.bind("<Escape>", lambda _: self._toggle() if self.expanded else None)
        root.bind("<Return>", self._enter)

    def px(self, units):
        return round(units * self.scale)

    def font(self, size, bold=False):
        return ("Segoe UI Semibold" if bold else "Segoe UI", -self.px(size))

    def _label(self, parent, text, size, color=MUTED, bold=False, **kw):
        return tk.Label(
            parent,
            text=text,
            padx=0,
            pady=0,
            bd=0,
            anchor="w",
            font=self.font(size, bold),
            bg=parent["bg"],
            fg=color,
            **kw,
        )

    def _rule(self, parent):
        tk.Frame(parent, bg=RULE, height=1).pack(fill="x")

    def _button(self, parent, text, style, icon, command, compound="left"):
        return ttk.Button(
            parent,
            text=text,
            style=style + ".TButton",
            width=0,
            cursor="hand2",
            image=self.images[icon],
            compound=compound,
            command=command,
        )

    def _styles(self):
        p = self.px
        style = self.style
        strip = asset(self.root, "controls.png")
        for i, name in enumerate(CONTROLS):
            self.images[name] = scaled(strip, p(20), i)

        def background(name, pad, color, hover, stroke=None, outer=PAPER, radius=8):
            r = p(radius)
            normal, active, focus = (
                rounded_tile(self.root, r, fill, line, outer)
                for fill, line in ((color, stroke or color), (hover, stroke or hover), (color, "#4eac85"))
            )
            self.images[name] = normal, active, focus
            style.element_create(
                name,
                "image",
                normal,
                ("focus", focus),
                ("active", active),
                border=r,
                padding=tuple(map(p, pad)),
                sticky="nsew",
            )

        background("Panel", (0, 0), SOFT, SOFT, radius=10)
        style.layout("Panel.TFrame", [("Panel", {"sticky": "nsew"})])

        for name, size, color, pad, base, hover, stroke, outer in [
            ("Primary", 16, PAPER, (16, 12), GREEN, "#10543b", None, PAPER),
            ("Browser", 14, GREEN, (12, 9), PAPER, "#e5f4eb", "#c4d9ce", PAPER),
            ("Link", 13, MUTED, (10, 6), PAPER, SOFT, None, PAPER),
            ("Stop", 13, RED, (10, 6), PAPER, "#fdf0ee", None, PAPER),
        ]:
            key = name + ".TButton"
            background(name, pad, base, hover, stroke, outer)
            style.layout(
                key, [(name, {"sticky": "nsew", "children": [("Button.label", {"sticky": "nsew"})]})]
            )
            style.configure(key, foreground=color, font=self.font(size, True), anchor="center", space=p(6))
        for state, (fg, base) in BADGES.items():
            name = state.replace(" ", "") + "Pill"
            background(name, (11, 4), base, base, radius=12)
            style.layout(
                name + ".TLabel",
                [(name, {"sticky": "nsew", "children": [("Label.label", {"sticky": "nsew"})]})],
            )
            style.configure(name + ".TLabel", foreground=fg)
        style.configure(
            "Activity.Horizontal.TProgressbar",
            troughcolor=RULE,
            background=GREEN,
            borderwidth=0,
            thickness=p(4),
        )

    def _banner(self):
        p = self.px
        image = asset(self.root, "landscape.png")
        self.images["scene"] = scaled(image, p(448))
        mark = asset(self.root, "mark.png")
        self.images["logo"] = scaled(mark, p(32))
        icon = asset(self.root, "icon.png")
        self.root.iconphoto(True, icon.subsample(3), icon.subsample(6))
        self.banner = tk.Canvas(self.root, width=p(448), height=p(132), bd=0, highlightthickness=0)
        self.banner.pack()
        self.banner.create_image(0, 0, anchor="nw", image=self.images["scene"])
        self.banner.create_image(p(24), p(55), anchor="w", image=self.images["logo"])
        self.banner.create_text(
            p(65), p(53), anchor="w", text="VMerger", font=self.font(28, True), fill=PAPER
        )

    def _options(self):
        p = self.px
        for key in OPTIONS:
            tile = tk.Canvas(
                self.chooser,
                width=self.body_width,
                height=p(62),
                bd=0,
                highlightthickness=0,
                bg=PAPER,
                cursor="hand2",
                takefocus=True,
            )
            tile.pack(fill="x", pady=(0, p(6)))
            self.tiles[key] = tile
            for event in ("<Button-1>", "<space>", "<Return>"):
                tile.bind(event, lambda _, name=key: self._select(name))
            for event in ("<FocusIn>", "<FocusOut>", "<Enter>", "<Leave>"):
                tile.bind(event, lambda _: self._paint())

    def _select(self, key):
        self.mode.set(key)
        self._change_mode()
        return "break"

    def _paint(self):
        p = self.px
        for name, canvas in self.tiles.items():
            canvas.delete("all")
            active = self.mode.get() == name
            focused = self.root.focus_get() == canvas
            hovered = canvas.winfo_containing(*canvas.winfo_pointerxy()) == canvas
            stroke = "#329c71" if focused else GREEN if active else "#88ac9c" if hovered else "#dce6e0"
            color = "#eaf6ef" if active else SOFT if hovered else PAPER
            w, h, r = self.body_width - p(2), p(60), p(14)
            canvas.create_polygon(
                p(2),
                r,
                p(2),
                p(2),
                r,
                p(2),
                w - r,
                p(2),
                w,
                p(2),
                w,
                r,
                w,
                h - r,
                w,
                h,
                w - r,
                h,
                r,
                h,
                p(2),
                h,
                p(2),
                h - r,
                smooth=True,
                fill=color,
                outline=stroke,
                width=max(1, p(2) if focused else p(1)),
            )
            canvas.create_oval(
                p(16),
                p(23),
                p(32),
                p(39),
                outline=GREEN if active else "#98a9a0",
                width=max(1, p(1.5)),
                fill=PAPER,
            )
            if active:
                canvas.create_oval(p(20), p(27), p(28), p(35), outline=GREEN, fill=GREEN)
            title, detail = OPTIONS[name]
            canvas.create_text(p(46), p(20), anchor="w", font=self.font(15, True), fill=INK, text=title)
            canvas.create_text(p(46), p(41), anchor="w", font=self.font(13), fill=MUTED, text=detail)

    def _enter(self, event):
        if isinstance(event.widget, ttk.Button):
            event.widget.invoke()
        elif event.widget is self.root:
            self.primary.invoke()
        return "break"

    def _menu(self):
        button = self.mode_button
        self.menu.tk_popup(button.winfo_rootx(), button.winfo_rooty() + button.winfo_height())

    def _change_mode(self):
        if self.state == "Needs attention":
            self.expanded = False
            self.show("Stopped")
        else:
            self.show("Stopped")

    def _describe(self):
        self.description.configure(text=DESCRIPTIONS[self.mode.get()], fg=MUTED)

    def _toggle(self):
        self.expanded = not self.expanded
        self._layout()

    def _layout(self):
        self.toggle.configure(image=self.images["up" if self.expanded else "down"])
        self.signin.pack_forget()
        self.secondary.pack_forget()
        self.chooser.pack_forget()
        self.recovery.pack_forget()
        self.details.pack_forget()
        self.folder.pack_forget()
        if self.expanded:
            self.details.pack(fill="x")
        elif self.state == "Stopped":
            self.folder.pack(side="right")
        if self.state == "Ready":
            self.secondary.pack(fill="x", pady=(self.px(8), 0))
            self.signin.pack(side="left", fill="x", expand=True, padx=(self.px(4), 0))
            if self.expanded:
                self.recovery.pack(fill="x", padx=self.px(14), pady=(0, self.px(6)))
        if self.state == "Stopped" and not self.expanded:
            self.chooser.pack(fill="x", before=self.primary, pady=(self.px(12), self.px(10)))
            self._paint()
        if (self.compact or self.state == "Needs attention") and self.expanded:
            self.banner.pack_forget()
        elif not self.banner.winfo_manager():
            self.banner.pack(before=self.body)

    def open_folder(self):
        self._open(self.data)

    def open_log(self):
        self._open(self.data / "launcher.log")

    def _open(self, path):
        try:
            os.startfile(path)
        except OSError:
            messagebox.showerror("VMerger", f"Could not open {path}", parent=self.root)

    def copied(self):
        if self.copy_timer:
            self.root.after_cancel(self.copy_timer)
        self.copy.configure(text="Copied", image=self.images["check"])
        self.hint.configure(text="Paste with Ctrl+V to sign in.", fg=GREEN)
        self.copy_timer = self.root.after(5000, self._reset_copy)

    def _reset_copy(self):
        self.copy_timer = None
        self.copy.configure(text="Copy workspace key", image=self.images["copy"])
        self.hint.configure(text="For manual sign-in only", fg=MUTED)

    def report(self, key, value):
        color = {"Ready": GREEN, "Configured": GREEN, "Needs attention": RED}.get(value, MUTED)
        self.values[key].configure(text=value, fg=color)
        if self.state == "Starting" and value in {"Starting", "Initializing"} and key in STAGES:
            self.description.configure(text=STAGES[key])

    def show(self, state, message="", owned=False):
        self.state = state
        ready = state == "Ready"
        failed = state == "Needs attention"
        idle = state == "Stopped" or (failed and not owned)
        busy = state in {"Starting", "Stopping"}
        p = self.px
        if self.copy_timer:
            self.root.after_cancel(self.copy_timer)
        self._reset_copy()
        if state in {"Stopped", "Starting"}:
            for name in self.values:
                self.report(name, "Stopped" if state == "Stopped" else "Waiting")
        if failed and not owned:
            for name, label in self.values.items():
                if label["text"] in {"Starting", "Initializing"}:
                    self.report(name, "Needs attention")
                elif label["text"] == "Waiting":
                    self.report(name, "Stopped")
        self.badge.configure(text="●  " + state, style=state.replace(" ", "") + "Pill.TLabel")
        self.mode_button.pack_forget()
        self.mode_label.pack_forget()
        self.badge.pack_forget()
        self.eyebrow.pack_forget()
        self.description.pack_forget()
        if idle:
            self.eyebrow.configure(text="Editing mode" if self.mode.get() in OPTIONS else self.mode.get())
            self.eyebrow.pack(side="left")
            self.mode_button.pack(side="right")
        else:
            self.mode_label.pack(side="left", ipady=p(3))
            self.badge.pack(side="right")
        self.stop.pack_forget()
        self.error_log.pack_forget()
        self.progress.stop()
        self.progress.pack_forget()
        self.primary.pack_forget()
        self._describe()
        if message:
            self.description.configure(text=message, fg=RED if failed else MUTED)
        if message or state != "Stopped" or self.mode.get() not in OPTIONS:
            self.description.pack(fill="x", pady=(p(5), p(16)))
        if ready or idle:
            text, icon = ("Open editor", "play") if ready else ("Start editing", "play")
            if failed:
                text, icon = "Try again", "retry"
            self.primary.configure(text=text, image=self.images[icon])
            self.primary.pack(fill="x", pady=(p(10) if state == "Stopped" and self.expanded else 0, 0))
        if ready or (failed and owned):
            self.stop.pack(side="right")
        if failed:
            self.error_log.configure(text=f"Log  ·  {self.data / 'launcher.log'}")
            self.error_log.pack(fill="x", pady=(p(10), 0))
            self.expanded = True
        if busy:
            self.progress.pack(fill="x", pady=(0, p(6)))
            self.progress.start(18)
        if ready or state == "Stopped":
            self.expanded = False
        self._layout()
