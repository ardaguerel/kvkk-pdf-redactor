"""The open documents, and the strip of tabs above the page."""
import os
import tkinter as tk
from dataclasses import dataclass, field

WAITING, READING, READY, WRITING, FAILED = "waiting", "reading", "ready", "writing", "failed"


@dataclass(eq=False)
class Tab:
    """One document with everything the window has to remember about it."""
    path: str
    state: str = WAITING
    password: str = None
    job: object = None
    page: int = 0
    seen: set = field(default_factory=set)
    zoom: float = 0.0
    fits: bool = True               # the page fills the width of the window until the user zooms
    view: tuple = (0.0, 0.0)        # where the page was scrolled to
    saved: bool = False
    changed: bool = False           # boxes drawn or clicked since the last copy was saved
    stop: bool = False              # the work on it was cancelled
    done: tuple = (0, 0)            # pages worked on, pages in all
    error: str = ""
    result: object = None           # of saving, until it was shown

    @property
    def name(self):
        return os.path.basename(self.path)

    @property
    def busy(self):
        return self.state in (WAITING, READING, WRITING)

    @property
    def sign(self):
        if self.state in (READING, WRITING):
            return f"{100 * self.done[0] // self.done[1]}%" if self.done[1] else "…"
        return {WAITING: "…", FAILED: "!"}.get(self.state) or \
            ("!" if self.result and not self.result.ok else "●" if self.changed else "✓" if self.saved else "")


class Strip(tk.Canvas):
    """Tabs like in a browser: click to look, × or the middle button to close, wheel to scroll."""

    def __init__(self, parent, px, font, colours, select, close, add):
        super().__init__(parent, height=px(34), highlightthickness=0, background=colours["bar"])
        self.px, self.font, self.c = px, font, colours
        self.select, self.close, self.add = select, close, add
        self.tabs, self.now, self.over, self.places, self.short = [], None, None, [], {}
        self.measure = tk.font.Font(font=font).measure
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Button-1>", self._click)
        self.bind("<Button-2>", self._middle)
        self.bind("<Motion>", self._motion)
        self.bind("<Leave>", lambda e: self._hover(None))
        self.bind("<MouseWheel>", lambda e: self._scroll(-1 if e.delta > 0 else 1))
        self.bind("<Button-4>", lambda e: self._scroll(-1))
        self.bind("<Button-5>", lambda e: self._scroll(1))

    def show(self, tabs, now):
        moved = now is not self.now or len(tabs) != len(self.tabs)
        self.tabs, self.now = list(tabs), now
        self.draw(moved)

    def _short(self, text, room):
        """The name without its middle if there is no room: files are often told apart by the end of their names.
        Measuring is slow, so the answer is kept."""
        if (text, room) not in self.short:
            fits, end, low, high = text, "…" + text[-7:], 0, len(text) - 7
            if self.measure(text) > room:
                while low < high:
                    mid = (low + high + 1) // 2
                    low, high = (mid, high) if self.measure(text[:mid] + end) <= room else (low, mid - 1)
                fits = text[:max(low, 1)] + end
            self.short[text, room] = fits
        return self.short[text, room]

    def draw(self, find=False):
        self.delete("all")
        p, c, h = self.px, self.c, self.px(34)
        self.places = []
        if not self.tabs:
            return
        wide = min(max((self.winfo_width() - p(40)) // len(self.tabs), p(120)), p(230))
        for n, tab in enumerate(self.tabs):
            x0, x1, now = n * wide, (n + 1) * wide - p(3), tab is self.now
            hover = self.over and self.over[0] is tab
            self.create_rectangle(x0, p(3), x1, h, outline="", fill=c["tab_now"] if now else c["tab_over"] if hover else c["tab"])
            if now:
                self.create_rectangle(x0, p(3), x1, p(5), outline="", fill=c["drawn"])
            left = x0 + p(10)
            room = x1 - p(26) - left - (p(38) if tab.busy else p(16) if tab.sign else 0)
            if tab.sign:
                colour = c["look"] if tab.sign in "!●" else c["keep"] if tab.sign == "✓" else c["muted"]
                item = self.create_text(left, h // 2 + p(1), text=tab.sign, anchor="w", font=self.font, fill=colour)
                left = self.bbox(item)[2] + p(5)
            self.create_text(left, h // 2 + p(1), anchor="w", font=self.font, fill=c["text"] if now else c["muted"],
                             text=self._short(tab.name, room))
            x, y, r = x1 - p(13), h // 2 + p(1), p(4)
            if hover and self.over[1]:
                self.create_rectangle(x - p(9), y - p(9), x + p(9), y + p(9), outline="", fill=c["cross"])
            for a, b in ((-r, r), (r, -r)):
                self.create_line(x + a, y - r, x + b, y + r, fill=c["text"] if now or hover else c["muted"], width=max(p(1), 1))
            self.places.append((x0, x1, tab))
        x = len(self.tabs) * wide + p(6)
        self.create_text(x + p(11), h // 2, text="+", font=(self.font[0], self.font[1] + 5), fill=c["text"])
        self.places.append((x, x + p(24), None))
        self.configure(scrollregion=(0, 0, x + p(28), h))
        if find and self.now in self.tabs:         # the tab you look at is always to be seen
            n, whole, seen = self.tabs.index(self.now), x + p(28), self.winfo_width()
            if n * wide < self.canvasx(0):
                self.xview_moveto(n * wide / whole)
            elif (n + 1) * wide > self.canvasx(0) + seen:
                self.xview_moveto(((n + 1) * wide - seen + p(4)) / whole)

    def _at(self, e):
        """(tab, on the cross?), None for the plus sign, False for nothing"""
        x = self.canvasx(e.x)
        for x0, x1, tab in self.places:
            if x0 <= x <= x1:
                return (tab, x > x1 - self.px(24)) if tab else None
        return False

    def _click(self, e):
        hit = self._at(e)
        if hit is None:
            self.add()
        elif hit:
            (self.close if hit[1] else self.select)(hit[0])

    def _middle(self, e):
        hit = self._at(e)
        if hit:
            self.close(hit[0])

    def _motion(self, e):
        self._hover(self._at(e) or None)

    def _hover(self, over):
        if over != self.over:
            self.over = over
            self.draw()

    def _scroll(self, step):
        if self.xview() != (0.0, 1.0):
            self.xview_scroll(step * 3, "units")
