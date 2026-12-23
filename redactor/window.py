"""The program window: Tkinter with the Sun Valley theme and drag and drop."""
import json
import locale
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import webbrowser
from tkinter import filedialog, messagebox, simpledialog, ttk

import numpy as np
import pymupdf

from . import __version__
from .core import IMAGE_TYPES, Job, NeedPassword
from .detect import Options
from .pool import Processes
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
NAVY, DESK, CARD, MUTED = "#1b3a6b", "#e4e8ee", "#ffffff", "#5f6b7a"
CLOUD = ("google drive", "googledrive", "my drive", "drive'ım", "onedrive", "dropbox", "icloud")
LINKS = (("CV", "https://ardaguerel.github.io/CV"), ("LinkedIn", "https://www.linkedin.com/in/ardagurel"),
         ("GitHub", "https://github.com/ardaguerel/kvkk-pdf-redactor"))


def asset(name):
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "assets", name)


def settings_file():
    base = os.environ.get("APPDATA") or os.path.expanduser("~/.config")
    return os.path.join(base, "KVKK PDF Redactor", "settings.json")


class Window(tk.Tk, *([TkinterDnD.DnDWrapper] if TkinterDnD else [])):
    def __init__(self, paths=()):
        super().__init__()
        self.withdraw()
        self.pool = Processes()
        self.job, self.page, self.seen, self.zoom = None, 0, set(), 1.0
        self.busy, self.queue, self.image, self.start = False, queue.Queue(), None, None
        self.waiting, self.step = [], None
        s = self._load()
        lang = s.get("lang") or ("tr" if (locale.getlocale()[0] or "").lower().startswith(("tr", "turk")) else "en")
        self.lang = tk.StringVar(value=lang)
        self.v = {k: tk.BooleanVar(value=s.get(k, d)) for k, d in
                  (("protocol", True), ("names", True), ("codes", True), ("flat", False))}
        self.look = tk.BooleanVar(value=False)
        self._keep_text, self._tape_text = "\n".join(s.get("keep", [])), ""
        self.k = max(self.winfo_fpixels("1i") / 96, 1.0)            # scaling of the screen
        self._style()
        w, h = min(self.px(1240), self.winfo_screenwidth() - 40), min(self.px(860), self.winfo_screenheight() - 90)
        self.geometry(f"{w}x{h}+{(self.winfo_screenwidth() - w) // 2}+{max((self.winfo_screenheight() - h) // 2 - 20, 0)}")
        self.minsize(self.px(980), self.px(640))
        try:
            self.icon = tk.PhotoImage(file=asset("icon.png"))
            self.iconphoto(True, self.icon)
        except tk.TclError:
            self.icon = None
        self.frame = None
        self._build()
        self._accept_drops()
        self.bind("<Prior>", lambda e: self.go(-1))
        self.bind("<Next>", lambda e: self.go(1))
        self.bind("<Control-o>", lambda e: self.ask_file())
        self.bind("<Control-s>", lambda e: self.save())
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.deiconify()
        self.after(60, self._poll)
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
                return json.load(f)
        except (OSError, ValueError):
            return {}

    def _store(self):
        """Saves options and the keep list. Words to tape are never saved: they are personal data."""
        data = {k: v.get() for k, v in self.v.items()}
        data |= {"lang": self.lang.get(), "keep": self._lines(self.keep)}
        try:
            os.makedirs(os.path.dirname(settings_file()), exist_ok=True)
            with open(settings_file(), "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=1)
        except OSError:
            pass

    def close(self):
        self.stop = True
        self._store()
        self.pool.close()
        self.destroy()

    # ------------------------------------------------------------ look

    def _style(self):
        if sv_ttk:
            sv_ttk.set_theme("light")
        st = ttk.Style(self)
        base = ("Segoe UI", 10) if os.name == "nt" else ("DejaVu Sans", 9)
        self.f = {"base": base, "bold": (base[0], base[1], "bold"), "small": (base[0], base[1] - 1),
                  "big": (base[0], base[1] + 9), "title": (base[0], base[1] + 3, "bold")}
        for name in ("TLabel", "TButton", "TCheckbutton", "Accent.TButton", "Switch.TCheckbutton", "Treeview", "Toolbutton"):
            st.configure(name, font=base)
        st.configure("Treeview", rowheight=self.px(25))
        st.configure("Note.TLabel", font=self.f["small"], foreground=MUTED)
        st.configure("Head.TLabel", font=self.f["bold"])
        self.configure(background=ttk.Style(self).lookup("TFrame", "background") or "#fafafa")

    def _field(self, parent, content):
        """A text box with a thin frame, in the style of the theme."""
        edge = tk.Frame(parent, background="#c5ccd6")
        w = tk.Text(edge, height=2, width=10, font=self.f["base"], relief="flat", borderwidth=0, padx=6, pady=4,
                    background=CARD, highlightthickness=0, undo=True)
        w.insert("1.0", content)
        w.pack(fill="x", padx=1, pady=1)
        w.bind("<FocusIn>", lambda e: edge.configure(background=DRAWN))
        w.bind("<FocusOut>", lambda e: edge.configure(background="#c5ccd6"))
        edge.pack(fill="x", pady=(2, 0))
        return w

    def _build(self):
        if self.frame:
            self._keep_text, self._tape_text = self.keep.get("1.0", "end-1c"), self.tape.get("1.0", "end-1c")
            self.frame.destroy()
        self.title(self.t("title"))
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
        self.b_next = ttk.Button(bar, command=self.next_file)
        ttk.Button(bar, text=self.t("lang"), command=self._switch).pack(side="right")
        ttk.Checkbutton(bar, text=self.t("look"), variable=self.look, command=self.show,
                        style="Switch.TCheckbutton" if sv_ttk else "TCheckbutton").pack(side="right", padx=p(16))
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
        for key, note in (("protocol", "o_protocol_note"), ("names", None), ("codes", None), ("flat", "o_flat_note")):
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
        self.tree.tag_configure("on", foreground=TAPE)
        self.tree.tag_configure("off", foreground=KEEP)
        self.tree.tag_configure("mine", foreground=DRAWN)
        sb = ttk.Scrollbar(lst, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.grid(row=1, column=0, sticky="nsew")
        sb.grid(row=1, column=1, sticky="ns")
        self.tree.bind("<ButtonRelease-1>", self._tree_click)
        self.tree.bind("<space>", lambda e: self._tree_toggle(self.tree.focus()))

        mid = ttk.Frame(f)
        mid.grid(row=1, column=1, sticky="nsew")
        mid.rowconfigure(1, weight=1)
        mid.columnconfigure(0, weight=1)
        legend = self.legend = ttk.Frame(mid)
        legend.grid(row=0, column=0, columnspan=2, sticky="ew", pady=(0, p(6)))
        for colour, key in ((TAPE, "l_tape"), (KEEP, "l_keep"), (LOOK, "l_look"), (DRAWN, "l_drawn")):
            tk.Frame(legend, background=colour, width=p(12), height=p(12)).pack(side="left", padx=(0, p(5)))
            ttk.Label(legend, text=self.t(key), style="Note.TLabel").pack(side="left", padx=(0, p(16)))
        c = self.canvas = tk.Canvas(mid, background=DESK, highlightthickness=0)
        vs, hs = ttk.Scrollbar(mid, command=c.yview), ttk.Scrollbar(mid, orient="horizontal", command=c.xview)

        def fitting(bar):                          # a scrollbar is only there when it is needed
            def put(lo, hi):
                (bar.grid_remove if float(lo) <= 0 and float(hi) >= 1 else bar.grid)()
                bar.set(lo, hi)
            return put

        c.configure(yscrollcommand=fitting(vs), xscrollcommand=fitting(hs))
        c.grid(row=1, column=0, sticky="nsew")
        vs.grid(row=1, column=1, sticky="ns")
        hs.grid(row=2, column=0, sticky="ew")
        c.bind("<ButtonPress-1>", self._down)
        c.bind("<B1-Motion>", self._move)
        c.bind("<ButtonRelease-1>", self._up)
        c.bind("<ButtonPress-3>", self._right)
        c.bind("<MouseWheel>", lambda e: c.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        c.bind("<Control-MouseWheel>", lambda e: self.scale(1.1 if e.delta > 0 else 1 / 1.1))
        c.bind("<Button-4>", lambda e: c.yview_scroll(-1, "units"))
        c.bind("<Button-5>", lambda e: c.yview_scroll(1, "units"))
        c.bind("<Configure>", lambda e: self.show() if not self.job or self.busy else None)

        low = ttk.Frame(f)
        low.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(p(8), 0))
        about = ttk.Label(low, text=f"{self.t('by')}  ·  {__version__}", style="Note.TLabel", cursor="hand2")
        about.pack(side="right")
        about.bind("<Button-1>", lambda e: self.about())
        self.status = ttk.Label(low, style="Note.TLabel")
        self.status.pack(side="left")
        self.show()
        self._show_queue()

    def _switch(self):
        if not self.busy:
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
        d.lift()
        d.focus_set()

    def about(self):
        d, b = self._dialog(self.t("about"))
        p = self.px
        if self.icon:
            ttk.Label(b, image=self.icon).pack()
        ttk.Label(b, text=f"{self.t('title')} {__version__}", font=self.f["title"]).pack(pady=(p(10), p(2)))
        ttk.Label(b, text="Arda GÜREL", font=self.f["title"], foreground=NAVY).pack()
        row = ttk.Frame(b)
        row.pack(pady=p(8))
        for name, url in LINKS:
            ttk.Button(row, text=name, command=lambda u=url: webbrowser.open(u)).pack(side="left", padx=p(4))
        ttk.Label(b, text=self.t("about_text"), wraplength=p(400), justify="center").pack(pady=p(6))
        ttk.Label(b, text=self.t("licence"), wraplength=p(420), justify="center", style="Note.TLabel").pack(pady=(0, p(12)))
        ttk.Button(b, text=self.t("close"), command=d.destroy).pack()
        self._present(d)
        return d

    @staticmethod
    def _lines(widget):
        return [x.strip() for x in widget.get("1.0", "end").splitlines() if x.strip()]

    # ------------------------------------------------------------ files: dropped, chosen, waiting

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
        self.canvas.itemconfigure("zone", outline=DRAWN if on else "#9aa7b8", width=self.px(3 if on else 2))

    def take(self, paths):
        """Opens the first file; the others wait until it is done."""
        self._hover(False)
        good = [p for p in paths if p.lower().endswith((".pdf",) + IMAGE_TYPES) and os.path.isfile(p)]
        bad = [os.path.basename(p) for p in paths if p not in good]
        self.waiting += good
        if good and not self.busy and (self.job is None or len(good) == 1 or self.saved):
            self.next_file()
        self._show_queue()
        if bad:
            messagebox.showwarning(self.t("title"), self.t("wrong_type", "\n".join(bad[:8])))

    def next_file(self):
        if self.waiting and not self.busy:
            path = self.waiting.pop(0)
            self._show_queue()
            self.open(path)

    def _show_queue(self):
        if self.waiting:
            self.b_next.configure(text=self.t("queue", len(self.waiting)))
            self.b_next.pack(side="left")
        else:
            self.b_next.pack_forget()

    def ask_file(self):
        if self.busy:
            return
        p = filedialog.askopenfilenames(filetypes=[("PDF, JPG, PNG, TIFF", "*.pdf *.jpg *.jpeg *.png *.tif *.tiff *.bmp"),
                                                   ("*", "*.*")])
        if p:
            self.take(p)

    # ------------------------------------------------------------ background work

    def _work(self, job, done):
        """Runs job(progress) in a thread. The window does not touch the PDF while it runs."""
        self.busy, self.stop, self.step = True, False, None
        for b in (self.b_open, self.b_save, self.b_next):
            b.state(["disabled"])

        def progress(n, total):
            self.queue.put(("progress", n, total))
            return not self.stop

        def run():
            try:
                self.queue.put(("done", done, job(progress)))
            except Exception as e:                 # shown to the user, never swallowed
                self.queue.put(("error", e))

        threading.Thread(target=run, daemon=True).start()

    def _progress(self, n, total):
        """A card in the middle of the page area with bar and cancel button."""
        c, p = self.canvas, self.px
        if self.step is None:
            card = ttk.Frame(c, padding=p(20), style="Card.TFrame" if sv_ttk else "TFrame")
            self.step = (ttk.Label(card, font=self.f["bold"], anchor="center", width=34),
                         ttk.Progressbar(card, length=p(280)))
            self.step[0].pack()
            self.step[1].pack(pady=p(12))
            ttk.Button(card, text=self.t("cancel"), command=self._cancel).pack()
            c.create_window(c.canvasx(c.winfo_width() / 2), c.canvasy(c.winfo_height() / 2), window=card, tags="card")
        half = total // 2
        if self.mode == "reading":
            words, now, of = self.t("reading"), n, total
        else:
            words, now, of = (self.t("writing"), n, half) if n < half else (self.t("checking"), n - half, half)
        self.step[0].configure(text=f"{words}: {min(now + 1, of)} / {of}")
        self.step[1].configure(maximum=max(total, 1), value=max(n, 0.03 * total))

    def _cancel(self):
        self.stop = True

    def _poll(self):
        try:
            while True:
                m = self.queue.get_nowait()
                if m[0] == "progress":
                    self._progress(m[1], m[2])
                    continue
                self.busy, self.step = False, None
                self.canvas.delete("card")
                for b in (self.b_open, self.b_save, self.b_next):
                    b.state(["!disabled"])
                if m[0] == "done":
                    m[1](m[2])
                elif isinstance(m[1], PermissionError):
                    messagebox.showwarning(self.t("title"), self.t("in_use"))
                else:
                    messagebox.showerror(self.t("title"), self.t("failed", m[1]))
        except queue.Empty:
            pass
        self.after(60, self._poll)

    # ------------------------------------------------------------ open and find

    saved = False
    mode = "reading"

    def open(self, path):
        password = None
        while True:
            try:
                job = Job(path, password, self.pool)
                break
            except NeedPassword:
                password = simpledialog.askstring(self.t("title"), self.t("password"), show="*", parent=self)
                if password is None:
                    return
            except Exception as e:
                messagebox.showerror(self.t("title"), self.t("bad_file", e))
                return

        before = self.job, self.page, self.seen, self.saved
        self.job, self.page, self.seen, self.saved, self.mode = job, 0, set(), False, "reading"
        self._fit()
        self.show()                                # the first page is there at once, the marks follow

        def ready(ok):
            if not ok:
                self.job, self.page, self.seen, self.saved = before
                self.show()
                return
            job.find(self.options())
            self._fit()
            self.show()
            self.title(f"{os.path.basename(path)} – {self.t('title')}")
            notes = []
            if job.signed:
                notes.append(self.t("signed"))
            if any(x in os.path.abspath(path).lower() for x in CLOUD):
                notes.append(self.t("cloud"))
            if notes:
                messagebox.showinfo(self.t("title"), "\n\n".join(notes))

        self._work(job.read, ready)

    def options(self):
        return Options(protocol_no=self.v["protocol"].get(), unlabelled_names=self.v["names"].get(),
                       barcodes=self.v["codes"].get(), keep=self._lines(self.keep), tape=self._lines(self.tape))

    def refresh(self):
        if self.job and not self.busy:
            self.job.find(self.options())
            self.show()

    # ------------------------------------------------------------ show

    def _fit(self):
        self.update_idletasks()
        r = self.job.doc[self.page].rect
        self.zoom = max(0.5, min((self.canvas.winfo_width() - self.px(48)) / r.width, 1.7 * self.k))

    def scale(self, f):
        if self.job and not self.busy:
            self.zoom = max(0.4, min(self.zoom * f, 5))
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
        c.create_rectangle(x - bw // 2, y - bh // 2, x + bw // 2, y + bh // 2, fill="#f6f8fb", outline="#9aa7b8",
                           width=p(2), dash=(8, 6), tags="zone")
        if self.icon:
            c.create_image(x, y - p(70), image=self.icon)
        c.create_text(x, y + p(22), text=self.t("drop"), font=self.f["big"], fill=NAVY)
        c.create_text(x, y + p(56), text=self.t("drop_or"), font=self.f["base"], fill=MUTED)
        c.create_text(x, y + p(80), text=self.t("drop_types"), font=self.f["small"], fill=MUTED)
        c.create_text(x, y + bh // 2 + p(20), text=self.t("drop_note"), font=self.f["small"], fill=MUTED)

    def show(self):
        c = self.canvas
        c.delete("page")
        if not self.job:
            c.delete("all")
            self.l_page.configure(text="")
            self.l_zoom.configure(text="")
            self.legend.grid_remove()
            self._empty()
            return
        if self.busy and self.step:
            return
        c.delete("all")
        self.legend.grid()
        z, page = self.zoom, self.job.doc[self.page]
        pix = page.get_pixmap(matrix=pymupdf.Matrix(z, z), alpha=False)
        ready = len(self.job.info) == len(self.job) and self.job.detector is not None
        self.image = tk.PhotoImage(data=self._tinted(pix, z) if ready and not self.look.get() else pix.tobytes("ppm"))
        m = self.px(14)                            # the page lies on the desk with a margin and a shadow
        self.dx = dx = max((c.winfo_width() - pix.w) // 2, m)
        self.dy = dy = m
        c.create_rectangle(dx + 3, dy + 4, dx + pix.w + 4, dy + pix.h + 5, fill="#c3cad5", outline="")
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

        gaps = [r for n, _, r in self.job.open_labels() if n == self.page]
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
        note = (self.t("coarse", info.coarse) if info.coarse else self.t("turned") if info.turn else
                self.t("gap") if gaps else self.t("help"))
        warn = bool(info.coarse or gaps)
        self.status.configure(text=f"{note}      {self.t('seen', len(self.seen), len(self.job))}"
                                   + (f"  ·  {self.t('scanned')}" if info.scanned else ""),
                              foreground=LOOK if warn else MUTED)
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
        self.saved = False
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
        if not self.job and not self.busy:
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
                self.saved = False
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
        if not self.job or self.busy or self.job.detector is None:
            return

        def ask(message):
            return messagebox.askyesno(self.t("title"), message, icon="warning")

        lang = self.lang.get()
        unseen = [str(n + 1) for n in range(len(self.job)) if n not in self.seen]
        if unseen and not ask(self.t("unseen", ", ".join(unseen[:20]))):
            return
        gaps = [f"{self.t('page')} {n + 1}: {kind('coarse', lang)} {p.coarse} dpi"
                for n, p in enumerate(self.job.info) if p.coarse]
        gaps += [f"{self.t('page')} {n + 1}: {kind(k, lang)}" for n, k, _ in self.job.open_labels()]
        if gaps and not ask(self.t("gaps", "\n".join(gaps[:12]))):
            return
        if not any(h.tape for h in self.job.all_hits()) and not ask(self.t("nothing")):
            return
        label = self.t("label")
        target = self.job.target(label, self.t("bad"))[0]
        if os.path.exists(target) and target not in self.job.written and \
                not messagebox.askokcancel(self.t("title"), self.t("replace", target)):
            return
        flat, bad, job = self.v["flat"].get(), self.t("bad"), self.job
        self._store()
        self.mode = "writing"
        self._work(lambda progress: job.save(flatten=flat, progress=progress, label=label, bad=bad), self._saved)

    def _saved(self, r):
        self.show()
        if r is None:
            return
        self.saved = r.ok
        p, lang = self.px, self.lang.get()
        d, b = self._dialog(self.t("title"))
        colour = KEEP if r.ok else TAPE
        ttk.Label(b, text=self.t("pass_title" if r.ok else "fail_title"), font=self.f["title"], foreground=colour,
                  wraplength=p(470)).pack(anchor="w")
        ttk.Label(b, text=self.t("pass" if r.ok else "fail"), wraplength=p(470)).pack(anchor="w", pady=(p(6), p(10)))
        if not r.ok:
            rows = [f"{self.t('page')} {n}: {kind(k, lang)} {kind(m, lang)}" if n else f"{self.t('file')}: {kind(k, lang)}"
                    for n, k, m in r.left]
            ttk.Label(b, text="\n".join(rows[:12]), foreground=TAPE, wraplength=p(470)).pack(anchor="w", pady=(0, p(10)))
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
        if self.waiting and r.ok:
            ttk.Button(row, text=self.t("queue", len(self.waiting)),
                       command=lambda: (d.destroy(), self.next_file())).pack(side="left", padx=(0, p(6)))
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
