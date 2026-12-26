"""Work on single pages: reading, taping, checking. Every page is a small PDF of its own, so that
several pages can be handled at the same time in separate processes."""
import re
from dataclasses import dataclass, field
from statistics import median

import numpy as np
import pymupdf

from . import rules as R
from .detect import Detector
from .pictures import even, tilt
from .reader import NoReader
from .pages import barcodes, coverage, inside, read_digital, read_ocr, read_second, text_turn, unreadable, OCR_DPI, _array, _pixmap

SMALL = 8.5                     # letters with fewer dots than this are not read reliably
NAME_WIDTH = 90                 # shortest tape over a name, in points, where there is room


@dataclass
class PageInfo:
    scanned: bool = False
    letters: float = 0              # height of the letters in the scan, in dots
    coarse: float = 0               # the same, if they are too small for reliable OCR
    again: int = 0                  # resolution for a second look at a photo or a coarse scan
    print_only: bool = False        # the second reader did not start, so handwriting was not read
    unread: bool = False            # there is something on the page, but hardly a word could be read
    turn: int = 0                   # it lay on its side by this angle
    lean: float = 0                 # it was tilted by this angle
    codes: list = field(default_factory=list)
    rows: list = field(default_factory=list)
    second: list = field(default_factory=list)                     # the same page, read by the second reader
    unclear: list = field(default_factory=list)                    # writing that neither of them could read


@dataclass
class Task:
    """All that is needed to tape or check one page."""
    n: int
    data: bytes
    info: PageInfo
    hits: list
    options: object
    known: dict                     # people, dates, numbers and doctors found in the whole file
    flatten: bool = False


def _strings(raw):
    """A PDF object plus its strings in plain bytes: <FEFF0041> and (\\376\\377\\000A) both hide text."""
    out = [raw]
    for m in re.finditer(rb"<([0-9A-Fa-f\s]{8,})>", raw):
        h = re.sub(rb"\s", b"", m.group(1))
        out.append(bytes.fromhex((h + b"0" * (len(h) % 2)).decode()))
    short = {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}

    def plain(m):
        return bytes([int(m.group(1), 8) & 255]) if m.group(1) else short.get(m.group(2), m.group(2))

    out.append(re.sub(rb"\\(?:([0-7]{1,3})|(.))", plain, raw, flags=re.S))
    return b"\n".join(out)


# ---------------------------------------------------------------- read

def read_page(data, n):
    """Returns (PageInfo, new page or None). A page that lies on its side comes back upright."""
    doc, changed = pymupdf.open("pdf", data), False
    page = doc[0]
    turn = text_turn(page)
    if turn:
        page.set_rotation(turn)
        page.remove_rotation()
        doc, changed = pymupdf.open("pdf", doc.tobytes()), True
        page = doc[0]
    dpi, lean = _resolution(page), _lean(page)
    if lean:
        doc, changed = _turned(page, -lean), True
        page = doc[0]
    info = _read(page, n, dpi)
    if info.turn:                                  # a scan: replace it by its upright picture
        turn = info.turn
        doc, changed = _turned(page, turn), True
        page = doc[0]
        info = _read(page, n, dpi)
    info.turn, info.lean = turn, -lean
    return info, doc.tobytes() if changed else None


def _turned(page, angle):
    """The page as a picture, turned by this angle."""
    pix, doc = _pixmap(page, 300, angle), pymupdf.open()
    new = doc.new_page(width=pix.w * 72 / 300, height=pix.h * 72 / 300)
    new.insert_image(new.rect, stream=pix.tobytes("jpeg", jpg_quality=90))
    return doc


def _resolution(page):
    """Dots per inch of the picture that fills the page."""
    sizes = [i["width"] / max(pymupdf.Rect(i["bbox"]).width, 1) * 72 for i in page.get_image_info()
             if pymupdf.Rect(i["bbox"]).get_area() > 0.4 * page.rect.get_area()]
    return max(sizes, default=OCR_DPI)


def _lean(page):
    """By how many degrees a photographed or badly scanned page is tilted; 0 if it is not worth correcting."""
    if coverage(page)[0] < 0.5:
        return 0
    angle = tilt(even(_array(_pixmap(page, 100, gray=True))[:, :, 0].copy()))
    return angle if abs(angle) >= 1 else 0


def _read(page, n, dpi):
    info = PageInfo(codes=barcodes(page))
    rows = read_digital(page, n)
    text = "".join(w.text for r in rows for w in r.words)
    share, images = coverage(page)
    broken = sum(c == "\ufffd" or 0xE000 <= ord(c) <= 0xF8FF or ord(c) < 32 for c in text)
    drawn = bool(images) or len(text) < 15 and bool(page.get_cdrawings())
    info.scanned = share >= 0.5 or (len(text) < 15 and drawn) or broken > 0.05 * max(len(text), 1)
    if info.scanned:
        look = _array(_pixmap(page, 100, gray=True))[:, :, 0].copy()
        info.again = 400 if dpi < 180 else 220 if even(look) is not look else 0
        info.rows, info.turn = read_ocr(page, n, info.codes, again=info.again)
        info.letters = round(median(r.h for r in info.rows for _ in r.words) * dpi / 72, 1) if info.rows else 0
        info.coarse = info.letters if info.letters < SMALL else 0
        if not info.turn:
            unclear = []
            try:
                info.second, unclear = read_second(page, n, info.codes)
            except NoReader:
                info.print_only = True
            junk = unreadable(page, info.rows)
            info.unread = junk and unreadable(page, info.second)
            if junk and not info.unread:           # handwriting: the first reader saw only signs without meaning
                info.rows = []
            seen = [pymupdf.Rect(w.x0, w.y0, w.x1, w.y1) for row in info.second for w in row.words]
            info.unclear = [r for r in unclear if max(r.width, r.height) > 2 * min(r.width, r.height) and  # not an icon or a speck
                            sum((r & w).get_area() for w in seen if w.intersects(r)) < 0.4 * r.get_area()]
    elif share >= 0.01:                        # digital page with pictures: read those too
        extra, _ = read_ocr(page, n, info.codes)
        have = [pymupdf.Rect(w.x0, w.y0, w.x1, w.y1) for r in rows for w in r.words]
        for row in extra:
            words = [w for w in row.words if inside(w, images) and not inside(w, have)]
            if words:
                rows.append(type(row)(n, words, row.flat))
        info.rows = rows
        try:
            info.second = [type(row)(n, words, row.flat) for row in read_second(page, n, info.codes)[0]
                           if (words := [w for w in row.words if inside(w, images) and not inside(w, have)])]
        except NoReader:
            info.print_only = True
    else:
        info.rows = rows
    return info


# ---------------------------------------------------------------- tape

def tapes(hits, rect):
    """[(black rectangle, hit)] for one page. Names get a minimum width, so that length says less."""
    out = []
    for h in hits:
        if not h.tape:
            continue
        for r in h.rects:
            r = pymupdf.Rect(r)
            pad = 1.5 if h.row is None or not h.row.ocr else 2.5
            if h.row is not None and h.row.flat and h.kind in (R.PATIENT, R.RELATIVE, R.MAYBE, R.WORD):
                wide = NAME_WIDTH * min(rect.width / 595, 1)               # less on a small picture
                if r.width < wide:
                    limit = min([c[0] - 3 for c in h.row.cmap[h.b:] if c] + [rect.x1 - 20])
                    r.x1 = max(r.x1, min(r.x0 + wide, limit))
            out.append(((r + (-pad, -1.5, pad, 1.5)) & rect, h))
    return out


def write_page(task):
    """Returns (one-page PDF, whether it had to become a picture)."""
    doc = pymupdf.open("pdf", task.data)
    one = None if task.flatten or task.info.scanned else _digital(task, doc)
    if one is not None:
        return one.tobytes(), False
    return _picture(task, doc[0]).tobytes(), True


def _digital(task, doc):
    """One-page PDF with the text removed, or None if the page has to become an image."""
    page = doc[0]
    black = tapes(task.hits, page.rect)
    solid = [r for r, h in black if h.kind in (R.MANUAL, R.BARCODE)]
    if solid:
        for d in page.get_cdrawings():
            box = pymupdf.Rect(d["rect"])
            if any(box.intersects(r) or r.contains(box) for r in solid):
                return None                    # vector drawing under a box: only an image is safe
    one = pymupdf.open()
    one.insert_pdf(doc, annots=False, links=False, widgets=False)
    p = one[0]
    for r, h in black:
        inner = pymupdf.Rect(r)
        if h.row is not None and not h.row.flat:
            inner.x0 += 0.22 * r.width
            inner.x1 -= 0.22 * r.width
        elif h.kind not in (R.MANUAL, R.BARCODE) and r.height > 6:
            inner.y0 += 0.22 * r.height        # do not touch letters of the neighbouring lines
            inner.y1 -= 0.22 * r.height
        p.add_redact_annot(inner, fill=False)
    for w in (w for row in task.info.rows for w in row.words):
        if not w.ocr and not p.rect.intersects((w.x0, w.y0, w.x1, w.y1)):
            p.add_redact_annot((w.x0, w.y0, w.x1, w.y1), fill=False)      # text outside the page
    p.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
                       graphics=pymupdf.PDF_REDACT_LINE_ART_NONE, text=pymupdf.PDF_REDACT_TEXT_REMOVE)
    for r, _ in black:
        p.draw_rect(r, color=None, fill=(0, 0, 0))
    clean = pymupdf.open("pdf", one.tobytes(garbage=4, clean=True))
    return None if _still_inside(clean, task.hits) else clean


def _still_inside(one, hits):
    """Looks for taped text in every object of the file, for example in alternative texts."""
    shown = one[0].get_text(flags=pymupdf.TEXTFLAGS_TEXT | pymupdf.TEXT_IGNORE_ACTUALTEXT)
    visible = set(re.findall(r"[^\W_]+", R.fold(shown)))
    words = set()
    for h in hits:
        if h.tape and h.text:
            words.update(w for w in re.findall(r"[^\W_]+", h.text) if len(w) >= 4 and R.fold(w) not in visible)
    if not words:
        return False
    needles = set()
    for w in words:
        for v in (w, w.upper()):
            needles |= {v.encode("utf-16-be"), v.encode("utf-8"), v.encode("cp1254", "ignore")}
    needles = {x for x in needles if len(x) >= 4}
    for x in range(1, one.xref_length()):
        blob = one.xref_object(x).encode("utf-8", "ignore")
        if one.xref_is_stream(x) and "/FontFile" not in one.xref_object(x):
            blob += one.xref_stream(x) or b""
        blob = _strings(blob)
        if any(k in blob for k in needles):
            return True
    return False


def _picture(task, page):
    """The page as one flat picture, with the tape painted into the pixels."""
    dpi = 200
    for i in page.get_image_info():
        w = pymupdf.Rect(i["bbox"]).width
        if w > page.rect.width / 2:
            dpi = max(dpi, i["width"] / w * 72)
    dpi = int(min(max(dpi, 150), 300))
    pix = _pixmap(page, dpi)
    for r, _ in tapes(task.hits, page.rect):
        q = pymupdf.IRect((r * (dpi / 72)).round()) & pix.irect
        if not q.is_empty:
            pix.set_rect(q, (0, 0, 0))
    a = _array(pix)[::2, ::2].astype(np.int16)
    if max(abs(a[:, :, 0] - a[:, :, 2]).max(), abs(a[:, :, 0] - a[:, :, 1]).max()) < 24:
        pix = pymupdf.Pixmap(pymupdf.csGRAY, pix)
    one = pymupdf.open()
    p = one.new_page(width=page.rect.width, height=page.rect.height)
    p.insert_image(p.rect, stream=pix.tobytes("jpeg", jpg_quality=82))
    return one


# ---------------------------------------------------------------- check

def check_page(task):
    """Reads one page of the finished file from scratch: tape, text, OCR, barcodes."""
    left, n = [], task.n
    page = pymupdf.open("pdf", task.data)[0]
    marked = tapes(task.hits, page.rect)
    black = [r for r, _ in marked]
    img = _array(_pixmap(page, 100))
    for r, h in marked:                            # is the tape really there?
        q = pymupdf.IRect(((r + (1, 1, -1, -1)) * (100 / 72)).round()) & pymupdf.IRect(0, 0, img.shape[1], img.shape[0])
        if q.width > 1 and q.height > 1 and img[q.y0:q.y1, q.x0:q.x1].mean() > 40:
            left.append((n + 1, "tape missing", R.mask(h.text)))
    known = [r for h in task.hits if not h.tape for r in h.rects]
    looks = [read_digital(page, n)]
    if task.info.rows or not task.info.second:
        looks.append(read_ocr(page, n, turn=False, again=task.info.again)[0])
    if task.info.second:
        looks.append(read_second(page, n)[0])
    for rows in looks:
        rows = [type(r)(n, ws, r.flat) for r in rows if (ws := [w for w in r.words if not inside(w, black)])]
        check = Detector(task.options)
        check.people, check.dates = dict(task.known["people"]), set(task.known["dates"])
        check.numbers, check.doctors = dict(task.known["numbers"]), set(task.known["doctors"])
        check.black = black
        for h in check.run([rows], below=False):
            if not h.tape or any((h.rects[0] & k).get_area() > 0.4 * h.rects[0].get_area() for k in known):
                continue
            left.append((n + 1, h.kind, R.mask(h.text)))
    if task.options.barcodes:
        visible = [r for h in task.hits if h.kind == R.BARCODE and not h.tape for r in h.rects]
        left += [(n + 1, R.BARCODE, "") for r in barcodes(page) if not any(r.intersects(k) for k in visible)]
    return left


def warm_up():
    """Lets a new process load everything before the first page arrives."""
    return True
