"""The program window: Tkinter with the Sun Valley theme and drag and drop."""
import gc
import json
import locale
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, font, messagebox, ttk

import numpy as np
import pymupdf

from . import __version__
from .core import Job, NeedPassword, NoAccess
from .detect import Options
from .pages import LOCK
from .pictures import TYPES
from .pool import Processes
from .tabs import FAILED, READING, READY, WAITING, WRITING, Strip, Tab
from .texts import kind, text

try:
    import sv_ttk
except ImportError:                                # the program also works with the plain look
    sv_ttk = None
try:
    from tkinterdnd2 import DND_FILES, TkinterDnD
except ImportError:                                # ... and without drag and drop
    TkinterDnD = None

TAPE, KEEP, DRAWN, LOOK = "#d32f2f", "#2e7d32", "#1565c0", "#ef6c00"
# colours of the window; the boxes on the page keep theirs, because the paper stays white
LIGHT = {"back": "#fafafa", "text": "#1c1c1c", "title": "#1b3a6b", "desk": "#e4e8ee", "card": "#ffffff", "muted": "#5f6b7a",
         "edge": "#c5ccd6", "shadow": "#c3cad5", "zone": "#f6f8fb", "dash": "#9aa7b8", "note": "#fff4d6",
         "tape": TAPE, "keep": KEEP, "drawn": DRAWN, "look": "#c25700",
         "bar": "#fafafa", "tab": "#eceff3", "tab_over": "#dfe4ea", "tab_now": "#ffffff", "cross": "#c5ccd6"}
DARK = {"back": "#1c1c1c", "text": "#f0f0f0", "title": "#9cc2ff", "desk": "#121417", "card": "#2a2a2a", "muted": "#a3adba",
        "edge": "#4a4f57", "shadow": "#000000", "zone": "#1d2126", "dash": "#5d6875", "note": "#3d3420",
        "tape": "#ff7b7b", "keep": "#7bd47f", "drawn": "#6db3f8", "look": "#ffb04d",
        "bar": "#1c1c1c", "tab": "#262626", "tab_over": "#333333", "tab_now": "#3a3f46", "cross": "#5a6069"}
CLOUD = ("google drive", "googledrive", "my drive", "drive'ım", "onedrive", "dropbox", "icloud")
LINKS = (("CV", "https://ardaguerel.github.io/CV"), ("LinkedIn", "https://www.linkedin.com/in/ardagurel"),
         ("GitHub", "https://github.com/ardaguerel/kvkk-pdf-redactor"))


def asset(name):
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def settings_file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    return os.path.join(base, "KVKK PDF Redactor", "settings.json")


def dark_windows():
    """Does Windows itself use dark windows?"""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except (ImportError, OSError):
        return False


def of_tab(name, empty=None):
    """An attribute of the window that belongs to the document in front."""
    return property(lambda self: getattr(self.tab, name) if self.tab else empty,
                    lambda self, value: setattr(self.tab, name, value))


class Window(tk.Tk, *([TkinterDnD.DnDWrapper] if TkinterDnD else [])):
    job, page, seen, zoom = of_tab("job"), of_tab("page", 0), of_tab("seen", ()), of_tab("zoom", 1.0)
    saved, changed = of_tab("saved", False), of_tab("changed", False)

    @property
    def busy(self):
        """The document in front is being read or written."""
        return bool(self.tab) and self.tab.state != READY

    def __init__(self, paths=()):
        super().__init__()
        self.withdraw()
        self.pool = Processes()
        self.tabs, self.tab = [], None              # the open documents and the one in front
        self.at_work, self.queue = None, queue.Queue()             # the document that is being read or written
        self.image, self.start, self.step, self.later = None, None, None, None
        s = self._load()
        lang = s.get("lang") or ("tr" if (locale.getlocale()[0] or "").lower().startswith(("tr", "turk")) else "en")
        self.lang = tk.StringVar(value=lang)
        self.v = {k: tk.BooleanVar(value=s.get(k, d)) for k, d in
                  (("protocol", True), ("names", True), ("addresses", True), ("codes", True), ("flat", False))}
        self.look = tk.BooleanVar(value=False)
        self._keep_text, self._tape_text = "\n".join(s.get("keep", [])), ""
        self.applied = Options(protocol_no=self.v["protocol"].get(), unlabelled_names=self.v["names"].get(),
                               addresses=self.v["addresses"].get(), barcodes=self.v["codes"].get(), keep=list(s.get("keep", [])), tape=[])
        self.k = max(self.winfo_fpixels("1i") / 96, 1.0)            # scaling of the screen
        self.dark = tk.BooleanVar(value=s.get("dark", dark_windows()))
        self._style()
        w, h = min(self.px(1240), self.winfo_screenwidth() - 40), min(self.px(860), self.winfo_screenheight() - 90)
        self.geometry(f"{w}x{h}+{(self.winfo_screenwidth() - w) // 2}+{max((self.winfo_screenheight() - h) // 2 - 20, 0)}")
        self.minsize(self.px(980), self.px(640))
        try:
            self.icon = tk.PhotoImage(file=asset("icon.png"))
            if os.name == "nt":
                self.iconbitmap(default=asset("icon.ico"))         # holds a sharp picture for every size
            else:
                self.iconphoto(True, self.icon)
            if self.k < 1.75:
                self.icon = self.icon.subsample(2)
        except tk.TclError:
            self.icon = None
        self.frame = None
        self._build()
        self._accept_drops()
        self.bind("<Prior>", lambda e: self.go(-1))
        self.bind("<Next>", lambda e: self.go(1))
        self.bind("<Control-o>", lambda e: self.ask_file())
        self.bind("<Control-s>", lambda e: self.save())
        self.bind("<Control-w>", lambda e: self.close_tab())
        self.bind("<Control-Tab>", lambda e: self._step_tab(1))
        for keys in ("<Control-Shift-Tab>", "<Control-ISO_Left_Tab>"):
            try:
                self.bind(keys, lambda e: self._step_tab(-1))
            except tk.TclError:
                pass
        for keys in ("<Control-o>", "<Control-Tab>", "<Control-w>"):     # not for the two text fields
            self.unbind_class("Text", keys)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.deiconify()
        self._title_bar(self)
        # Python must not tidy up pictures of the window while the background thread is at work: Tk can crash then.
        gc.disable()
        self.closed, self.tidy, self.polling = False, 0, self.after(60, self._poll)
        if paths:
            self.after(200, lambda: self.take(paths))

    def t(self, key, *a):
        return text(key, self.lang.get(), *a)

    def px(self, n):
        return round(n * self.k)

    # ------------------------------------------------------------ settings

    @staticmethod
    def _load():
        try:
            with open(settings_file(), encoding="utf-8") as f:
                data = json.load(f)
                return data if isinstance(data, dict) else {}
        except (OSError, ValueError):
            return {}

    def _store(self):
        """Saves options and the keep list. Words to tape are never saved: they are personal data."""
        data = {k: v.get() for k, v in self.v.items()}
        data |= {"lang": self.lang.get(), "dark": self.dark.get(), "keep": self._lines(self.keep)}
        try:
            os.makedirs(os.path.dirname(settings_file()), exist_ok=True)
            with open(settings_file(), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def close(self):
        open_ones = [t.name for t in self.tabs if t.changed]
        if open_ones and not messagebox.askokcancel(self.t("title"), self.t("unsaved_all", "\n".join(open_ones[:10])), icon="warning"):
            return
        for t in self.tabs:
            t.stop = True
        self._store()
        self.closed = True
        self.after_cancel(self.polling)
        self.pool.close()
        self.destroy()
        gc.collect()
        gc.enable()

    # ------------------------------------------------------------ look

    def _style(self):
        dark = self.dark.get()
        self.c = DARK if dark else LIGHT
        if sv_ttk:
            sv_ttk.set_theme("dark" if dark else "light")
            # The theme gives plain Tk widgets its colours a moment later, over the ones set here. So: now, and only once.
            self.tk.call("configure_colors")
            self.tk.call("bind", self.winfo_class(), "<<ThemeChanged>>", "")
        else:
            self.c = LIGHT
        st = ttk.Style(self)
        base = ("Segoe UI", 10) if os.name == "nt" else ("DejaVu Sans", 9)
        self.f = {"base": base, "bold": (base[0], base[1], "bold"), "small": (base[0], base[1] - 1),
                  "big": (base[0], base[1] + 9), "title": (base[0], base[1] + 3, "bold")}
        for name in ("TLabel", "TButton", "TCheckbutton", "Accent.TButton", "Switch.TCheckbutton", "Treeview", "Toolbutton"):
            st.configure(name, font=base)
        st.configure("Treeview", rowheight=self.px(25))
        st.configure("Note.TLabel", font=self.f["small"], foreground=self.c["muted"])
        st.configure("Head.TLabel", font=self.f["bold"])
        self.configure(background=st.lookup("TFrame", "background") or self.c["back"])

    def _title_bar(self, window):
        """Windows draws the title bar itself and has to be told that it should be dark."""
        if os.name != "nt":
            return
        import ctypes
        try:
            window.update_idletasks()
            handle = ctypes.windll.user32.GetParent(window.winfo_id())
            value = ctypes.c_int(int(self.dark.get()))
            ctypes.windll.dwmapi.DwmSetWindowAttribute(handle, 20, ctypes.byref(value), ctypes.sizeof(value))
        except (OSError, AttributeError):
            pass

    def _switch_look(self):
        self.dark.set(not self.dark.get())
        self._style()
        self._build()
        self._title_bar(self)
        self._store()

    def _field(self, parent, content):
        """A text box with a thin frame, in the style of the theme."""
        c = self.c
        edge = tk.Frame(parent, background=c["edge"])
        w = tk.Text(edge, height=2, width=10, font=self.f["base"], relief="flat", borderwidth=0, padx=6, pady=4,
                    background=c["card"], foreground=c["text"], insertbackground=c["text"], selectbackground=DRAWN,
                    selectforeground="#ffffff", highlightthickness=0, undo=True)
        w.insert("1.0", content)
        w.pack(fill="x", padx=1, pady=1)
        w.bind("<FocusIn>", lambda e: edge.configure(background=c["drawn"]))
        w.bind("<FocusOut>", lambda e: edge.configure(background=c["edge"]))
        edge.pack(fill="x", pady=(2, 0))
        return w

    def _build(self):
        if self.frame:
            self._keep_text, self._tape_text = self.keep.get("1.0", "end-1c"), self.tape.get("1.0", "end-1c")
            self.frame.destroy()
        self._title()
        p = self.px
        f = self.frame = ttk.Frame(self, padding=(p(12), p(10), p(12), p(6)))
        f.pack(fill="both", expand=True)
        f.columnconfigure(1, weight=1)
        f.rowconfigure(1, weight=1)

        bar = ttk.Frame(f)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, p(10)))
        self.b_open = ttk.Button(bar, text=self.t("open"), command=self.ask_file)
        self.b_open.pack(side="left")
        self.b_save = ttk.Button(bar, text=self.t("save"), command=self.save,
                                 style="Accent.TButton" if sv_ttk else "TButton")
        self.b_save.pack(side="left", padx=p(8))
        ttk.Button(bar, text=self.t("lang"), command=self._switch).pack(side="right")
        if sv_ttk:
            ttk.Button(bar, text=self.t("to_light" if self.dark.get() else "to_dark"),
                       command=self._switch_look).pack(side="right", padx=p(8))
        ttk.Checkbutton(bar, text=self.t("look"), variable=self.look, command=self.show,
                        style="Switch.TCheckbutton" if sv_ttk else "TCheckbutton").pack(side="right", padx=p(10))
        ttk.Button(bar, text="+", width=2, command=lambda: self.scale(1.2)).pack(side="right")
        self.l_zoom = ttk.Label(bar, width=6, anchor="center")
        self.l_zoom.pack(side="right")
        ttk.Button(bar, text="−", width=2, command=lambda: self.scale(1 / 1.2)).pack(side="right")
        ttk.Button(bar, text="›", width=2, command=lambda: self.go(1)).pack(side="right", padx=(0, p(18)))
        self.l_page = ttk.Label(bar, width=13, anchor="center", style="Head.TLabel")
        self.l_page.pack(side="right")
        ttk.Button(bar, text="‹", width=2, command=lambda: self.go(-1)).pack(side="right")

        side = ttk.Frame(f, width=p(318))
        side.grid(row=1, column=0, sticky="ns", padx=(0, p(12)))
        side.grid_propagate(False)
        side.columnconfigure(0, weight=1)
        side.rowconfigure(1, weight=1)
        box = ttk.Frame(side, padding=p(12), style="Card.TFrame" if sv_ttk else "TFrame")
        box.grid(row=0, column=0, sticky="ew")
        ttk.Label(box, text=self.t("options"), style="Head.TLabel").pack(anchor="w", pady=(0, p(4)))
        for key, note in (("protocol", "o_protocol_note"), ("names", None), ("addresses", "o_addresses_note"), ("codes", None), ("flat", "o_flat_note")):
            ttk.Checkbutton(box, text=self.t("o_" + key), variable=self.v[key],
                            command=self.refresh if key != "flat" else lambda: None).pack(anchor="w")
            if note:
                ttk.Label(box, text=self.t(note), style="Note.TLabel", wraplength=p(255)).pack(anchor="w", padx=(p(30), 0))
        for key in ("keep", "tape"):
            ttk.Label(box, text=self.t(key)).pack(anchor="w", pady=(p(8), 0))
            setattr(self, key, self._field(box, getattr(self, f"_{key}_text")))
        ttk.Button(box, text=self.t("apply"), command=self.refresh).pack(anchor="e", pady=(p(8), 0))

        lst = ttk.Frame(side, padding=p(10), style="Card.TFrame" if sv_ttk else "TFrame")
        lst.grid(row=1, column=0, sticky="nsew", pady=(p(10), 0))
        lst.rowconfigure(1, weight=1)
        lst.columnconfigure(0, weight=1)
        self.l_found = ttk.Label(lst, text=self.t("found"), style="Head.TLabel")
        self.l_found.grid(row=0, column=0, sticky="w", pady=(0, p(4)))
        self.tree = ttk.Treeview(lst, columns=("p", "k", "t"), show="tree", selectmode="browse", height=4)
        for col, width, grow in (("#0", 40, False), ("p", 26, False), ("k", 92, False), ("t", 110, True)):
            self.tree.column(col, width=p(width), minwidth=p(20), stretch=grow)
        self.tree.tag_configure("on", foreground=self.c["tape"])
        self.tree.tag_configure("off", foreground=self.c["keep"])
        self.tree.tag_configure("mine", foreground=self.c["drawn"])
        sb = ttk.Scrollbar(lst, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        sb.grid(row=1, column=1, sticky="ns")
        self.tree.bind("<ButtonRelease-1>", self._tree_click)
        self.tree.bind("<space>", lambda e: self._tree_toggle(self.tree.focus()))

        mid = ttk.Frame(f)
        mid.grid(row=1, column=1, sticky="nsew")
        mid.rowconfigure(3, weight=1)
        mid.columnconfigure(0, weight=1)
        self.strip = Strip(mid, p, self.f["base"], self.c, self.select, self.close_tab, self.ask_file)
        self.strip.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, p(6)))
        self.l_note = tk.Label(mid, background=self.c["note"], foreground=self.c["text"], font=self.f["small"], anchor="w",
                               justify="left", padx=p(8), pady=p(4))
        self.l_note.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(0, p(6)))
        legend = self.legend = ttk.Frame(mid)
        legend.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, p(6)))
        for colour, key in ((TAPE, "l_tape"), (KEEP, "l_keep"), (LOOK, "l_look"), (DRAWN, "l_drawn")):
            tk.Frame(legend, background=colour, width=p(12), height=p(12)).pack(side="left", padx=(0, p(5)))
            ttk.Label(legend, text=self.t(key), style="Note.TLabel").pack(side="left", padx=(0, p(16)))
        c = self.canvas = tk.Canvas(mid, background=self.c["desk"], highlightthickness=0)
        vs, hs = ttk.Scrollbar(mid, command=c.yview), ttk.Scrollbar(mid, orient="horizontal", command=c.xview)

        def fitting(bar):                          # a scrollbar is only there when it is needed
            def put(lo, hi):
                (bar.grid_remove if float(lo) <= 0 and float(hi) >= 1 else bar.grid)()
                bar.set(lo, hi)
            return put

        c.configure(yscrollcommand=fitting(vs), xscrollcommand=fitting(hs))
        c.grid(row=3, column=0, sticky="nsew")
        vs.grid(row=3, column=1, sticky="ns")
        hs.grid(row=4, column=0, sticky="ew")
        c.bind("<ButtonPress-1>", self._down)
        c.bind("<B1-Motion>", self._move)
        c.bind("<ButtonRelease-1>", self._up)
        c.bind("<ButtonPress-3>", self._right)
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        c.bind("<Control-MouseWheel>", lambda e: self.scale(1.1 if e.delta > 0 else 1 / 1.1))
        c.bind("<Button-4>", lambda e: c.yview_scroll(-1, "units"))
        c.bind("<Button-5>", lambda e: c.yview_scroll(1, "units"))
        c.bind("<Configure>", lambda e: self._resized())

        low = ttk.Frame(f)
        low.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(p(8), 0))
        about = ttk.Label(low, text=f"{self.t('by')}  ·  {__version__}", style="Note.TLabel", cursor="hand2")
        about.pack(side="right")
        about.bind("<Button-1>", lambda e: self.about())
        self.status = ttk.Label(low, style="Note.TLabel")
        self.status.pack(side="left")
        self.step = None
        self.show()

    def _resized(self):
        """Draws again once the size of the window has settled."""
        if self.later:
            self.after_cancel(self.later)
        self.later = self.after(60, self._settled)

    def _settled(self):
        self.later = None
        self.l_note.configure(wraplength=max(self.canvas.winfo_width() - self.px(20), 200))
        self.show()

    def _switch(self):
        self.lang.set("en" if self.lang.get() == "tr" else "tr")
        self._build()

    def _dialog(self, title):
        d = tk.Toplevel(self)
        d.withdraw()
        d.title(title)
        d.configure(background=self.cget("background"))
        d.transient(self)
        d.resizable(False, False)
        body = ttk.Frame(d, padding=self.px(22))
        body.pack(fill="both", expand=True)
        d.bind("<Escape>", lambda e: d.destroy())
        return d, body

    def _present(self, d):
        d.update_idletasks()
        x = self.winfo_rootx() + (self.winfo_width() - d.winfo_reqwidth()) // 2
        y = self.winfo_rooty() + (self.winfo_height() - d.winfo_reqheight()) // 3
        d.geometry(f"+{max(x, 0)}+{max(y, 0)}")
        d.deiconify()
        self._title_bar(d)
        d.lift()
        d.focus_set()

    def about(self):
        d, b = self._dialog(self.t("about"))
        p = self.px
        if self.icon:
            ttk.Label(b, image=self.icon).pack()
        ttk.Label(b, text=f"{self.t('title')} {__version__}", font=self.f["title"]).pack(pady=(p(10), p(2)))
        ttk.Label(b, text="Arda GÜREL", font=self.f["title"], foreground=self.c["title"]).pack()
        row = ttk.Frame(b)
        row.pack(pady=p(8))
        for name, url in LINKS:
            ttk.Button(row, text=name, command=lambda u=url: webbrowser.open(u)).pack(side="left", padx=p(4))
        ttk.Label(b, text=self.t("about_text"), wraplength=p(400), justify="center").pack(pady=p(6))
        ttk.Label(b, text=self.t("licence"), wraplength=p(420), justify="center", style="Note.TLabel").pack(pady=(0, p(12)))
        ttk.Button(b, text=self.t("close"), command=d.destroy).pack()
        self._present(d)
        return d

    def _ask_password(self, name):
        """A small window for the password of a protected PDF. None if the user gives up."""
        d, b = self._dialog(self.t("title"))
        given = []
        ttk.Label(b, text=self.t("password", name), wraplength=self.px(380)).pack(anchor="w")
        field = ttk.Entry(b, show="•", width=36, font=self.f["base"])
        field.pack(fill="x", pady=self.px(12))

        def take(_=None):
            given.append(field.get())
            d.destroy()

        row = ttk.Frame(b)
        row.pack(anchor="e")
        ttk.Button(row, text=self.t("cancel"), command=d.destroy).pack(side="left", padx=self.px(6))
        ttk.Button(row, text="OK", command=take, style="Accent.TButton" if sv_ttk else "TButton").pack(side="left")
        field.bind("<Return>", take)
        self._present(d)
        d.grab_set()
        field.focus_set()
        self.wait_window(d)
        return given[0] if given else None

    def _title(self):
        name = self.tab.name + " – " if self.tab else ""
        self.title(name + self.t("title"))

    @staticmethod
    def _lines(widget):
        return [x.strip() for x in widget.get("1.0", "end").splitlines() if x.strip()]

    # ------------------------------------------------------------ files: dropped or chosen

    def _accept_drops(self):
        self.drops = False
        if TkinterDnD:
            try:
                TkinterDnD._require(self)
                self.drop_target_register(DND_FILES)
                self.dnd_bind("<<DropEnter>>", lambda e: self._hover(True) or e.action)
                self.dnd_bind("<<DropLeave>>", lambda e: self._hover(False) or e.action)
                self.dnd_bind("<<Drop>>", self._dropped)
                self.drops = True
            except (tk.TclError, RuntimeError, AttributeError):
                pass

    def _dropped(self, e):
        paths = self.tk.splitlist(e.data)
        self.after(50, lambda: self.take(paths))   # let the Explorer go first
        return e.action

    def _hover(self, on):
        self.canvas.itemconfigure("zone", outline=self.c["drawn" if on else "dash"], width=self.px(3 if on else 2))

    def take(self, paths):
        """Opens every file in a tab of its own. They are read one after the other, in the background."""
        self._hover(False)
        good = [os.path.abspath(p) for p in paths if p.lower().endswith((".pdf",) + TYPES) and os.path.isfile(p)]
        bad = [os.path.basename(p) for p in paths if os.path.abspath(p) not in good]
        first = None
        for p in dict.fromkeys(good):
            tab = next((t for t in self.tabs if os.path.normcase(t.path) == os.path.normcase(p)), None)
            if not tab:                            # a file that is open already only comes to the front
                tab = Tab(p)
                self.tabs.append(tab)
            first = first or tab
        if first:
            self.select(first)
            self._go_on()
        if bad:
            messagebox.showwarning(self.t("title"), self.t("wrong_type", "\n".join(bad[:8])))

    def ask_file(self):
        types = " ".join("*" + x for x in (".pdf",) + TYPES)
        p = filedialog.askopenfilenames(filetypes=[(self.t("drop_types"), types), ("*", "*.*")])
        if p:
            self.take(p)

    # ------------------------------------------------------------ tabs

    def select(self, tab):
        """Brings a document to the front."""
        if self.tab and self.tab is not tab:
            self.tab.view = self.canvas.xview()[0], self.canvas.yview()[0]
        same, self.tab = self.tab is tab, tab
        self.start = None
        self._drop_card()
        if tab and tab.state == READY and tab.job.options != self.applied:
            self._find(tab)
        self._title()
        self.show()
        if tab and not same:
            self.canvas.xview_moveto(tab.view[0])
            self.canvas.yview_moveto(tab.view[1])
        if tab and tab.result and tab.state == READY:
            self._saved(tab)

    def _step_tab(self, step):
        if self.tab:
            self.select(self.tabs[(self.tabs.index(self.tab) + step) % len(self.tabs)])
        return "break"

    def close_tab(self, tab=None):
        """Closes a document. Asks before boxes and clicks that were not saved are lost."""
        tab = tab or self.tab
        if not tab or tab.changed and not messagebox.askokcancel(self.t("title"), self.t("unsaved", tab.name), icon="warning"):
            return
        tab.stop = True                            # if it is being read, that ends now
        with LOCK:                                 # frees the document
            tab.job = None
        n = self.tabs.index(tab)
        self.tabs.remove(tab)
        if tab is self.tab:
            self.tab = None
            self.select(self.tabs[min(n, len(self.tabs) - 1)] if self.tabs else None)
        else:
            self._strip()

    def _strip(self):
        self.strip.show(self.tabs, self.tab)
        (self.strip.grid if self.tabs else self.strip.grid_remove)()

    # ------------------------------------------------------------ background work

    def _go_on(self):
        """Starts the next piece of work: first what is to be saved, then the document in front, then the others."""
        if self.at_work:
            return
        todo = [t for t in self.tabs if t.state == WRITING] or [t for t in self.tabs if t.state == WAITING]
        if not todo:
            return
        tab = self.tab if self.tab in todo else todo[0]
        self.at_work, tab.stop, tab.done = tab, False, (0, 0)
        if tab.state == WAITING:
            tab.state, work = READING, self._read
        else:
            work = self._write
        self._strip()

        def run():
            try:
                self.queue.put(("done", tab, work(tab)))
            except Exception as e:                 # shown to the user, never swallowed
                self.queue.put(("error", tab, e))

        threading.Thread(target=run, daemon=True).start()

    def _progress_of(self, tab):
        def progress(n, total):
            self.queue.put(("progress", tab, (n, total)))
            return not tab.stop
        return progress

    def _read(self, tab):
        """Runs in the background. The first page can be seen at once, the marks follow."""
        job = Job(tab.path, tab.password, self.pool)
        self.queue.put(("opened", tab, job))
        if job.read(self._progress_of(tab)):
            job.find(self.applied)
            return job
        return None

    def _write(self, tab):
        return tab.job.save(progress=self._progress_of(tab), **tab.how)

    def _card(self):
        """A card in the middle of the page area with bar and cancel button."""
        c, p, tab = self.canvas, self.px, self.tab
        if self.step is None:
            card = ttk.Frame(c, padding=p(20), style="Card.TFrame" if sv_ttk else "TFrame")
            self.card = card
            self.step = (ttk.Label(card, font=self.f["bold"], anchor="center", width=34),
                         ttk.Progressbar(card, length=p(280)))
            self.step[0].pack()
            self.step[1].pack(pady=p(12))
            ttk.Button(card, text=self.t("cancel"), command=self._cancel).pack()
            c.create_window(c.canvasx(c.winfo_width() / 2), c.canvasy(c.winfo_height() / 2), window=card, tags="card")
        n, total = tab.done
        half = total // 2
        if tab.state == WAITING or not total:
            self.step[0].configure(text=self.t("waits" if self.at_work is not tab else "opening"))
            self.step[1].configure(maximum=1, value=0)
            return
        if tab.state == READING:
            words, now, of = self.t("reading"), n, total
        else:
            words, now, of = (self.t("writing"), n, half) if n < half else (self.t("checking"), n - half, half)
        self.step[0].configure(text=f"{words}: {min(now + 1, of)} / {of}")
        self.step[1].configure(maximum=max(total, 1), value=max(n, 0.03 * total))

    def _drop_card(self):
        if self.step:
            self.card.destroy()
        self.canvas.delete("card")
        self.step = None

    def _cancel(self):
        """Stops reading or writing the document in front."""
        tab = self.tab
        if tab and tab.state == WRITING:
            tab.stop = True
            if self.at_work is not tab:            # it had not started yet
                tab.state = READY
                self.select(tab)
        elif tab and tab.busy:
            self.close_tab(tab)

    def _poll(self):
        moved = None
        try:
            while True:
                what, tab, value = self.queue.get_nowait()
                if what == "progress":
                    tab.done, moved = value, tab
                elif what == "opened":
                    tab.job = value
                    if tab is self.tab:
                        self.show()
                else:
                    self.at_work = None
                    if tab in self.tabs:
                        (self._finished if what == "done" else self._failed)(tab, value)
                    self._go_on()
        except queue.Empty:
            if moved in self.tabs:
                self._strip()
                if moved is self.tab and moved.busy:
                    self._card()
        finally:                                   # also after an error, or no file would ever be finished again
            if not self.closed:
                self.tidy = (self.tidy + 1) % 100
                if self.tidy == 0 and LOCK.acquire(blocking=False):                # every six seconds
                    gc.collect()
                    LOCK.release()
                self.polling = self.after(60, self._poll)

    def _finished(self, tab, value):
        if tab.state == WRITING:
            tab.result = value
            if value:
                tab.saved, tab.changed = value.ok, False
        tab.state = READY
        if tab is self.tab:
            self.select(tab)
        else:
            self._strip()

    def _failed(self, tab, e):
        writing = tab.state == WRITING
        tab.state = READY if writing else FAILED
        if isinstance(e, NeedPassword):
            if tab.password is None or messagebox.askretrycancel(self.t("title"), self.t("wrong_password")):
                tab.password = self._ask_password(tab.name)
                if tab.password is not None:
                    tab.state = WAITING
                    self.show()
                    return
            self.close_tab(tab)
            return
        if not writing:                            # the tab stays and says why
            tab.job, tab.error = None, self.t("bad_file", e)
        if tab is self.tab or writing:
            self.select(tab)
        else:
            self._strip()
        if isinstance(e, NoAccess):
            self._other_folder()
        elif isinstance(e, PermissionError) and writing:
            messagebox.showwarning(self.t("title"), self.t("in_use"))
        elif writing:
            messagebox.showerror(self.t("title"), self.t("failed", e))

    # ------------------------------------------------------------ find

    def options(self):
        return Options(protocol_no=self.v["protocol"].get(), unlabelled_names=self.v["names"].get(),
                       addresses=self.v["addresses"].get(), barcodes=self.v["codes"].get(), keep=self._lines(self.keep), tape=self._lines(self.tape))

    def _find(self, tab):
        """Applies the options to one document. A saved copy counts only while the tapes stay the same."""
        def tapes():
            return {(h.key(), h.text) for h in tab.job.all_hits() if h.tape}

        before = tapes()
        tab.job.find(self.applied)
        if tapes() != before:
            tab.saved = False

    def refresh(self):
        """New options count for every open document; the others follow when they come to the front."""
        self.applied = self.options()
        if self.tab and self.tab.state == READY:
            self._find(self.tab)
            self.show()

    # ------------------------------------------------------------ show

    def _fit(self):
        self.update_idletasks()
        with LOCK:
            r = self.job.doc[self.page].rect
        self.zoom = max(0.2, min((self.canvas.winfo_width() - self.px(48)) / r.width, 1.7 * self.k))

    def scale(self, f):
        if self.job and not self.busy:
            self.zoom, self.tab.fits = max(0.2, min(self.zoom * f, 5)), False
            self.show()

    def go(self, step):
        if self.job and not self.busy and 0 <= self.page + step < len(self.job):
            self.page += step
            self.show()
            self.canvas.yview_moveto(0)

    def _empty(self):
        """The start page: a field to drop files on."""
        c, p = self.canvas, self.px
        w, h = max(c.winfo_width(), p(400)), max(c.winfo_height(), p(300))
        x, y = w // 2, h // 2
        bw, bh = min(p(520), w - p(60)), min(p(330), h - p(60))
        c.configure(cursor="hand2", scrollregion=(0, 0, w, h))
        c.create_rectangle(x - bw // 2, y - bh // 2, x + bw // 2, y + bh // 2, fill=self.c["zone"], outline=self.c["dash"],
                           width=p(2), dash=(8, 6), tags="zone")
        if self.icon:
            c.create_image(x, y - p(70), image=self.icon)
        c.create_text(x, y + p(22), text=self.t("drop"), font=self.f["big"], fill=self.c["title"])
        c.create_text(x, y + p(56), text=self.t("drop_or"), font=self.f["base"], fill=self.c["muted"])
        c.create_text(x, y + p(80), text=self.t("drop_types"), font=self.f["small"], fill=self.c["muted"])
        c.create_text(x, y + bh // 2 + p(20), text=self.t("drop_note"), font=self.f["small"], fill=self.c["muted"])

    def show(self):
        """Draws the document in front, or the start page."""
        c, tab = self.canvas, self.tab
        self._strip()
        ready = bool(tab) and tab.state == READY
        self.b_save.state(["!disabled" if ready else "disabled"])
        notes = self._notes(tab) if ready else []
        self.l_note.configure(text="\n".join(notes))
        (self.l_note.grid if notes else self.l_note.grid_remove)()
        c.delete("page")
        if not self.job:
            self._drop_card()
            c.delete("all")
            self.l_page.configure(text="")
            self.l_zoom.configure(text="")
            self.status.configure(text="")
            self.l_found.configure(text=self.t("found"))
            self.tree.delete(*self.tree.get_children())
            self.legend.grid_remove()
            c.configure(cursor="", scrollregion=(0, 0, 1, 1))
            if not tab:
                self._empty()
            elif tab.state == FAILED:
                c.create_text(c.winfo_width() // 2, c.winfo_height() // 2, text=tab.error, font=self.f["base"], justify="center",
                              fill=self.c["look"], width=self.px(460))
            else:
                self._card()
            return
        self._drop_card()
        c.delete("all")
        self.legend.grid()
        if tab.fits:
            self._fit()
        with LOCK:
            self._page(c, ready)
        if not ready:
            self._card()

    def _notes(self, tab):
        """What the user should know about this file."""
        out = [self.t("signed")] if tab.job.signed else []
        if any(x in tab.path.lower() for x in CLOUD):
            out.append(self.t("cloud"))
        return out

    def _page(self, c, ready):
        z, page = self.zoom, self.job.doc[self.page]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        self.image = tk.PhotoImage(data=self._tinted(pix, z) if ready and not self.look.get() else pix.tobytes("ppm"))
        m = self.px(14)                            # the page lies on the desk with a margin and a shadow
        self.dx = dx = max((c.winfo_width() - pix.w) // 2, m)
        self.dy = dy = m
        c.create_rectangle(dx + 3, dy + 4, dx + pix.w + 4, dy + pix.h + 5, fill=self.c["shadow"], outline="")
        c.create_image(dx, dy, image=self.image, anchor="nw")
        c.configure(cursor="crosshair", scrollregion=(0, 0, max(pix.w + 2 * dx, c.winfo_width()), pix.h + 2 * m))
        self.l_page.configure(text=f"{self.t('page')} {self.page + 1} / {len(self.job)}")
        self.l_zoom.configure(text=f"{round(100 * z / self.k)}%")
        if not ready:
            self.tree.delete(*self.tree.get_children())
            return                                 # still being read
        info = self.job.info[self.page]
        self.seen.add(self.page)

        def draw(r, grow=0, **how):
            c.create_rectangle(dx + (r.x0 - grow) * z, dy + (r.y0 - grow) * z,
                               dx + (r.x1 + grow) * z, dy + (r.y1 + grow) * z, **how)

        gaps = [r for n, _, r in self.job.open_labels() + self.job.unclear() if n == self.page]
        if self.look.get():
            for r, _ in self.job.tapes(self.page):
                draw(r, fill="black", outline="black")
        else:
            for h in self.job.all_hits(self.page):
                for r in h.rects:
                    if h.tape:
                        draw(r, 1, outline=DRAWN if h.kind == "manual" else TAPE, width=2)
                    else:
                        draw(r, 1, outline=KEEP, width=2, dash=(4, 3))
            for r in gaps:
                draw(r, 2, outline=LOOK, width=3)
        note = (self.t("unread") if info.unread else self.t("coarse", info.coarse) if info.coarse else
                self.t("print_only") if info.print_only else self.t("turned") if info.turn else
                self.t("gap") if gaps else self.t("help"))
        warn = bool(info.unread or info.coarse or info.print_only or gaps)
        self.status.configure(text=f"{note}      {self.t('seen', len(self.seen), len(self.job))}"
                                   + (f"  ·  {self.t('scanned')}" if info.scanned else ""),
                              foreground=self.c["look" if warn else "muted"])
        self._fill_tree()

    def _tinted(self, pix, z):
        """The page picture with a transparent colour over every mark, so that the text stays readable."""
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w * 3].reshape(pix.h, pix.w, 3).copy()
        for h in self.job.all_hits(self.page):
            colour = (187, 214, 248) if h.kind == "manual" else (255, 178, 178) if h.tape else (208, 238, 210)
            for r in h.rects:
                x0, y0 = max(int((r.x0 - 1) * z), 0), max(int((r.y0 - 1) * z), 0)
                part = a[y0:max(int((r.y1 + 1) * z) + 1, 0), x0:max(int((r.x1 + 1) * z) + 1, 0)]
                part[:] = (part.astype(np.uint16) * np.array(colour, np.uint16) // 255).astype(np.uint8)
        return b"P6 %d %d 255\n" % (pix.w, pix.h) + a.tobytes()

    def _fill_tree(self):
        top = self.tree.yview()[0]
        self.tree.delete(*self.tree.get_children())
        self.items = {}
        lang = self.lang.get()
        hits = sorted(self.job.all_hits(), key=lambda h: (h.page, h.rects[0].y0, h.rects[0].x0))
        for h in hits:
            i = self.tree.insert("", "end", text="■" if h.tape else "□",
                                 tags=("mine" if h.kind == "manual" else "on" if h.tape else "off",),
                                 values=(h.page + 1, kind(h.kind, lang), h.text))
            self.items[i] = h
        self.l_found.configure(text=f"{self.t('found')}  ({sum(h.tape for h in hits)} ■   {sum(not h.tape for h in hits)} □)")
        self.tree.yview_moveto(top)

    # ------------------------------------------------------------ mouse

    def _tree_click(self, e):
        i = self.tree.identify_row(e.y)
        if not i or self.busy:
            return
        h = self.items[i]
        if self.tree.identify_column(e.x) == "#0":
            self._tree_toggle(i)
        elif h.page != self.page:
            self.page = h.page
            self.show()

    def _tree_toggle(self, i):
        h = self.items.get(i)
        if h and not self.busy:
            self.toggle(h)

    def toggle(self, h):
        if h.kind == "manual":
            self.job.manual.remove(h)
        else:
            h.tape, h.changed = not h.tape, True
        self.saved, self.changed = False, True
        self.show()

    def _at(self, e):
        return self.canvas.canvasx(e.x), self.canvas.canvasy(e.y)

    def _point(self, x, y):
        return pymupdf.Point((x - self.dx) / self.zoom, (y - self.dy) / self.zoom)

    def _hit(self, x, y):
        p = self._point(x, y)
        inside = [h for h in self.job.all_hits(self.page) for r in h.rects if p in (r + (-2, -2, 2, 2))]
        return min(inside, key=lambda h: h.rects[0].get_area(), default=None)

    def _down(self, e):
        self.start = self._at(e) if self.job and not self.busy else None
        if not self.tab:
            self.ask_file()

    def _move(self, e):
        if self.start:
            self.canvas.delete("new")
            self.canvas.create_rectangle(*self.start, *self._at(e), outline=DRAWN, width=2, tags="new")

    def _up(self, e):
        if not self.start:
            return
        (x0, y0), (x1, y1) = self.start, self._at(e)
        self.start = None
        self.canvas.delete("new")
        if abs(x1 - x0) > 6 and abs(y1 - y0) > 6:
            r = pymupdf.Rect(self._point(min(x0, x1), min(y0, y1)), self._point(max(x0, x1), max(y0, y1)))
            r &= self.job.doc[self.page].rect
            if not r.is_empty:
                self.job.add_box(self.page, r)
                self.saved, self.changed = False, True
                self.show()
        else:
            h = self._hit(x1, y1)
            if h and h.kind != "manual":
                self.toggle(h)

    def _right(self, e):
        if self.job and not self.busy:
            h = self._hit(*self._at(e))
            if h and h.kind == "manual":
                self.toggle(h)

    # ------------------------------------------------------------ save

    def save(self):
        if not self.job or self.busy:
            return

        def ask(message):
            return messagebox.askyesno(self.t("title"), message, icon="warning")

        if self.applied != self.options():         # words were typed, but the button was not pressed
            self.refresh()
        lang = self.lang.get()
        unseen = [str(n + 1) for n in range(len(self.job)) if n not in self.seen]
        if unseen and not ask(self.t("unseen", ", ".join(unseen[:20]))):
            return
        gaps = [f"{self.t('page')} {n + 1}: {kind('coarse', lang)}"
                for n, p in enumerate(self.job.info) if p.coarse]
        gaps += [f"{self.t('page')} {n + 1}: {kind(k, lang)}" for k in ("print_only", "unread")
                 for n, p in enumerate(self.job.info) if getattr(p, k)]
        gaps += [f"{self.t('page')} {n + 1}: {kind(k, lang)}" for n, k, _ in self.job.open_labels() + self.job.unclear()]
        if gaps and not ask(self.t("gaps", "\n".join(gaps[:12]))):
            return
        if not any(h.tape for h in self.job.all_hits()) and not ask(self.t("nothing")):
            return
        label = self.t("label")
        target = self.job.target(label, self.t("bad"))[0]
        if os.path.exists(target) and target not in self.job.written and \
                not messagebox.askokcancel(self.t("title"), self.t("replace", target)):
            return
        self._store()
        self.tab.how = {"flatten": self.v["flat"].get(), "label": label, "bad": self.t("bad")}
        self.tab.state, self.tab.done = WRITING, (0, 0)
        self.show()
        self._go_on()

    def _other_folder(self):
        """The folder of the original is read-only, for example on a network drive."""
        if messagebox.askokcancel(self.t("title"), self.t("no_access", self.job.folder), icon="warning"):
            folder = filedialog.askdirectory(parent=self, mustexist=True)
            if folder:
                self.job.folder = os.path.normpath(folder)
                self.save()

    def _saved(self, tab):
        """Says how saving went. For a document in the background this waits until it comes to the front."""
        r, tab.result = tab.result, None
        p, lang = self.px, self.lang.get()
        d, b = self._dialog(self.t("title"))
        colour = self.c["keep" if r.ok else "tape"]
        ttk.Label(b, text=self.t("pass_title" if r.ok else "fail_title"), font=self.f["title"], foreground=colour,
                  wraplength=p(470)).pack(anchor="w")
        ttk.Label(b, text=self.t("pass" if r.ok else "fail"), wraplength=p(470)).pack(anchor="w", pady=(p(6), p(10)))
        if not r.ok:
            rows = [f"{self.t('page')} {n}: {kind(k, lang)} {kind(m, lang)}" if n else f"{self.t('file')}: {kind(k, lang)}"
                    for n, k, m in r.left]
            ttk.Label(b, text="\n".join(rows[:12]), foreground=self.c["tape"], wraplength=p(470)).pack(anchor="w", pady=(0, p(10)))
        ttk.Label(b, text=r.path, style="Note.TLabel", wraplength=p(470)).pack(anchor="w")
        if self.job.stem()[1]:
            ttk.Label(b, text=self.t("file_name"), style="Note.TLabel", wraplength=p(470)).pack(anchor="w", pady=(p(8), 0))
        if self.job.notes:
            ttk.Label(b, text=self.t("removed", ", ".join(kind(k, lang) for k in self.job.notes)),
                      style="Note.TLabel", wraplength=p(470)).pack(anchor="w", pady=(p(8), 0))
        row = ttk.Frame(b)
        row.pack(anchor="e", pady=(p(18), 0))
        ttk.Button(row, text=self.t("show_file"), command=lambda: self._reveal(r.path, False)).pack(side="left")
        ttk.Button(row, text=self.t("show_folder"), command=lambda: self._reveal(r.path, True)).pack(side="left", padx=p(6))
        left = [t for t in self.tabs if t is not tab and not t.saved and t.state != FAILED]
        if left and r.ok:
            ttk.Button(row, text=self.t("next", len(left)),
                       command=lambda: (d.destroy(), self.select(left[0]) if left[0] in self.tabs else None)).pack(side="left", padx=(0, p(6)))
        ttk.Button(row, text=self.t("close"), command=d.destroy,
                   style="Accent.TButton" if sv_ttk else "TButton").pack(side="left")
        self.result = d
        self._present(d)

    @staticmethod
    def _reveal(path, folder):
        try:
            if os.name == "nt":
                if folder:
                    subprocess.Popen(f'explorer /select,"{os.path.normpath(path)}"')
                else:
                    os.startfile(path)
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(path) if folder else path])
        except OSError:
            pass


def main(paths=()):
    if os.name == "nt":
        import ctypes
        try:                                       # sharp text on high-resolution screens, own icon in the taskbar
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("ArdaGurel.KVKKPDFRedactor")
        except (OSError, AttributeError):
            pass
    Window(paths).mainloop()
