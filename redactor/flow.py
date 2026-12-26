"""Puts text back together that runs over the end of a line, in a paragraph or in a narrow table cell.

A Joined line looks like a Row to the rules, but knows for every character on which row it stands.
"""
import re

from .pages import GAP, TOKEN, Token
from .rules import fold

HYPHEN = re.compile(r"[^\W\d_][-\u2010\u00ad]$")


class Piece:
    """A table cell, or a whole line of a paragraph."""
    __slots__ = ("row", "a", "b", "x0", "x1", "xs", "next", "full", "first")

    def __init__(self, row, a, b, starts):
        self.row, self.a, self.b = row, a, b
        r = row.rect(a, b)
        self.x0, self.x1 = r.x0, r.x1
        self.xs = [self.x0] + [x for x in (row.x_at(s) for s in starts if a < s < b) if x is not None]
        self.next, self.full, self.first = None, False, True

    def words(self):
        return [t for t in self.row.tokens if self.a <= t.a < self.b]


class Joined:
    """Lines that belong together, as one Row. seams: [(where the next line starts, is it a wrapped line?)]"""

    def __init__(self, pieces):
        rows = [p.row for p in pieces]
        self.page, self.flat, self.pieces = rows[0].page, False, pieces
        self.ocr, self.h, self.y = any(r.ocr for r in rows), rows[0].h, rows[0].y
        text, self.cmap, self.origin, self.seams = "", [], [], []
        for n, p in enumerate(pieces):
            a, b = p.a, p.b
            if n:
                if HYPHEN.search(text) and p.row.text[a].islower():        # "Ke-" and "mal"
                    text = text[:-1]
                    self.cmap.pop()
                    self.origin.pop()
                elif not HYPHEN.search(text):
                    text += " "
                    self.cmap.append(None)
                    self.origin.append(None)
                self.seams.append((len(text), pieces[n - 1].full))
            keep = [k for k in range(a, b) if p.row.text[k:k + 2] != "  "]           # a wide gap counts as one blank
            text += "".join(p.row.text[k] for k in keep)
            self.cmap += [p.row.cmap[k] for k in keep]
            self.origin += [(n, k) for k in keep]
        self.text, self.f = text, fold(text)
        self.tokens = [Token(m.group(), m.start(), m.end(), text[m.start()].isupper() or text[m.start()].isdigit())
                       for m in TOKEN.finditer(self.f)]

    def rect(self, a, b):
        return next((p.row.rect(p.a, p.b) for p in self.pieces), None)

    def x_at(self, a, right=False):
        return None

    def split(self, a, b):
        """[(row, start, end)] for a part of the text."""
        out = []
        for o in self.origin[a:b]:
            if o is None:
                continue
            row, k = self.pieces[o[0]].row, o[1]
            if out and out[-1][0] is row:
                out[-1][2] = k + 1
            else:
                out.append([row, k, k + 1])
        return out


def _justified(row, other):
    """Is this a line of a paragraph whose words were moved apart, and not a table? Both lines fill the same width."""
    def gaps(r):
        out, pos = [], r.text.find(GAP)
        while pos >= 0:
            x0, x1 = r.x_at(pos, True), r.x_at(pos)
            if x0 is not None and x1 is not None:
                out.append((x0, x1))
            pos = r.text.find(GAP, pos + len(GAP))
        return out

    h = max(row.h, 8)
    a, b = row.rect(0, len(row.text)), other.rect(0, len(other.text))
    mine, its = gaps(row), gaps(other)
    return a is not None and b is not None and 0 < abs(row.y - other.y) < 2.2 * h and abs(a.x0 - b.x0) < 0.8 * h and \
        a.x1 > b.x1 - 0.8 * h and len(row.tokens) > 1 and \
        all(x1 - x0 < (2.2 if its or abs(a.x1 - b.x1) > 0.4 * h else 5) * h for x0, x1 in mine) and \
        not any(abs(p[1] - q[1]) < 0.4 * h for p in mine for q in its)


def pieces(rows, labels):
    """All cells of a page, each with the one that goes on below it."""
    lines, flat = [], [row for row in rows if row.flat]
    for n, row in enumerate(flat):
        starts, cells, pos = [], [], 0
        for l in labels(row):                      # the value behind "Name:" is a place where the next line can start
            m = re.compile(r"[\s:;.=|\-]*").match(row.text, l[4])
            starts.append(m.end())
        whole = GAP in row.text and any(_justified(row, other) for other in flat[max(n - 1, 0):n] + flat[n + 1:n + 2])
        for cell in [row.text] if whole else row.text.split(GAP):
            a = pos + len(cell) - len(cell.lstrip())
            b = pos + len(cell.rstrip())
            if b > a and row.rect(a, b) is not None:
                cells.append(Piece(row, a, b, starts))
            pos += len(cell) + len(GAP)
        if cells:
            lines.append(cells)
    for n, cells in enumerate(lines):
        for p in cells:
            for below in lines[n + 1:n + 4]:
                dy = below[0].row.y - p.row.y
                if dy > 2.2 * max(p.row.h, below[0].row.h, 8):
                    break
                if dy < 0.5 * p.row.h:
                    continue
                q = _below(p, below)
                if q:
                    p.next, q.first = q, False
                    break
                if any(c.x0 < p.x1 and c.x1 > p.x0 for c in below):
                    break
    for cells in lines:                            # is a line full, so that the next word had to go below?
        for p in cells:
            if p.first and p.next:
                chain = [p]
                while chain[-1].next:
                    chain.append(chain[-1].next)
                limit = max(q.x1 for q in chain)
                for q, r in zip(chain, chain[1:]):
                    word = re.match(r"\S+", r.row.text[r.a:r.b]).end()
                    r_word = r.row.rect(r.a, r.a + word)
                    q.full = q.x1 + 0.2 * q.row.h + r_word.width > limit and len(q.words()) > 1
    return [p for cells in lines for p in cells]


def _below(p, cells):
    h = max(p.row.h, 8)
    for q in cells:
        if q.first and (min(abs(q.x0 - x) for x in p.xs) < 0.8 * h or                    # the same left edge
                        abs(q.x0 + q.x1 - p.x0 - p.x1) < 1.2 * h or                        # the same middle
                        len(cells) == 1 and -4 * h < q.x0 - p.x0 < 0 and p.x1 > q.x1 - 2 * h and len(p.words()) > 3):   # first line set in
            return q
    return None


def chains(cells):
    """Lists of pieces that follow each other."""
    out = []
    for p in cells:
        if p.first and p.next:
            chain = [p]
            while chain[-1].next:
                chain.append(chain[-1].next)
            out.append(chain)
    return out


def part(piece, a, b):
    """A copy of a piece with new ends."""
    q = Piece.__new__(Piece)
    for k in Piece.__slots__:
        setattr(q, k, getattr(piece, k))
    q.a, q.b = a, b
    while q.b > q.a and piece.row.text[q.b - 1].isspace():
        q.b -= 1
    while q.a < q.b and piece.row.text[q.a].isspace():
        q.a += 1
    return q


def ends(piece, front, n):
    """The first (front) or the last n words of a piece."""
    t = piece.words()
    if len(t) <= n:
        return piece
    return part(piece, piece.a, t[n].a) if front else part(piece, t[-n].a, piece.b)
