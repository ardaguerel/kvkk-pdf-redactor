"""Reading pages: words with positions, from the text layer or by OCR, and barcodes."""
import os
import re
import sys
import threading
import unicodedata
from statistics import median

import numpy as np
import pymupdf
from PIL import Image
import zxingcpp

from .pictures import even
from .reader import READABLE, read_picture
from .rules import fold

OCR_DPI = 300
LOCK = threading.RLock()         # MuPDF works for one thread at a time: the window and the reader take turns
LANGUAGES = "tur+eng"
SHORT = {"NO", "AD", "TC", "ID", "DT"}     # short words of a form
GAP = "   "                      # marks a column gap inside a row
TOKEN = re.compile(r"[^\W_]+")

pymupdf.TOOLS.mupdf_display_errors(False)
pymupdf.TOOLS.mupdf_display_warnings(False)


def tessdata() -> str:
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, "tessdata")


class Word:
    __slots__ = ("text", "boxes", "x0", "y0", "x1", "y1", "ocr", "cell")

    def __init__(self, text, boxes, ocr, cell=False):
        self.text, self.boxes, self.ocr = text, boxes, ocr
        self.cell = cell                           # a table line stands before this word
        self.x0 = min(b[0] for b in boxes)
        self.y0 = min(b[1] for b in boxes)
        self.x1 = max(b[2] for b in boxes)
        self.y1 = max(b[3] for b in boxes)

    @property
    def h(self):
        return max(self.y1 - self.y0, 1.0)

    @property
    def yc(self):
        return (self.y0 + self.y1) / 2


class Token:
    __slots__ = ("f", "a", "b", "cap")

    def __init__(self, f, a, b, cap):
        self.f, self.a, self.b, self.cap = f, a, b, cap


class Row:
    """One visual line: text, folded text, tokens, and the box of every character."""

    def __init__(self, page, words, flat=True):
        self.page, self.words, self.flat = page, words, flat
        self.ocr = any(w.ocr for w in words)
        text, self.cmap, prev = "", [], None
        for w in words:
            if prev is not None:
                wide = w.cell or w.x0 - prev.x1 > 1.0 * min(max(prev.h, w.h), 14)
                sep = GAP if flat and wide else " "
                text += sep
                self.cmap += [None] * len(sep)
            text += w.text
            self.cmap += w.boxes
            prev = w
        self.text = text
        self.f = fold(text)
        self.h = median(w.h for w in words)
        self.y = median(w.yc for w in words)
        self.tokens = [Token(m.group(), m.start(), m.end(),
                             text[m.start()].isupper() or text[m.start()].isdigit())
                       for m in TOKEN.finditer(self.f)]

    def __getstate__(self):
        """Rows travel between processes without their links to other rows."""
        return {k: v for k, v in self.__dict__.items() if k[0] != "_"}

    def rect(self, a, b):
        boxes = [c for c in self.cmap[a:b] if c]
        if not boxes:
            return None
        return pymupdf.Rect(min(c[0] for c in boxes), min(c[1] for c in boxes),
                            max(c[2] for c in boxes), max(c[3] for c in boxes))

    def x_at(self, a, right=False):
        r = range(a, len(self.cmap)) if not right else range(a, -1, -1)
        for i in r:
            if i < len(self.cmap) and self.cmap[i]:
                return self.cmap[i][2 if right else 0]
        return None


def _lines(page, ocr=False, scale=(1.0, 1.0)):
    """Yields (words, is_horizontal) for every text line on the page."""
    flags = pymupdf.TEXTFLAGS_RAWDICT & ~pymupdf.TEXT_PRESERVE_IMAGES & ~pymupdf.TEXT_PRESERVE_LIGATURES
    flags &= ~pymupdf.TEXT_MEDIABOX_CLIP          # also read text hidden outside the visible page
    flags |= pymupdf.TEXT_IGNORE_ACTUALTEXT        # read what is visible, not its alternative text
    sx, sy = scale
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", ()):
            words, text, boxes, cell = [], "", [], False

            def flush():
                nonlocal text, boxes, cell
                if text:
                    words.append(Word(text, boxes, ocr, cell))
                    cell = False
                text, boxes = "", []

            chars = [ch for span in line["spans"] for ch in span["chars"]]
            for k, ch in enumerate(chars):
                c = ch["c"]
                if ocr and c in "|¦":          # a table line, or a 1 inside a number
                    near = [chars[j]["c"] for j in (k - 1, k + 1) if 0 <= j < len(chars)]
                    if not (len(near) == 2 and all(x.isdigit() for x in near)):
                        flush()
                        cell = True
                        continue
                x0, y0, x1, y1 = ch["bbox"]
                box = (x0 * sx, y0 * sy, x1 * sx, y1 * sy)
                if not c.strip() or c in "\u200b\u00ad":
                    flush()
                    continue
                if unicodedata.combining(c) and text:
                    joined = unicodedata.normalize("NFC", text[-1] + c)
                    if len(joined) == 1:
                        text = text[:-1] + joined
                    continue
                if boxes and box[0] - boxes[-1][2] > (y1 - y0) * sy:
                    flush()
                for one in unicodedata.normalize("NFKC", c) or c:
                    if one.strip():
                        text += one
                        boxes.append(box)
            flush()
            words = [w for w in words if not ocr or w.y1 - w.y0 > 3]
            if words:
                dx, dy = line["dir"]
                yield words, (dx > 0.9 and abs(dy) < 0.4)


def _rows(page_no, lines):
    flat, rows = [], []
    slopes = []
    for words, horizontal in lines:
        if not horizontal:
            rows.append(Row(page_no, words, flat=False))
            continue
        flat += words
        if len(words) > 3 and words[-1].x1 - words[0].x0 > 120:
            slopes.append((words[-1].yc - words[0].yc) / (words[-1].x0 - words[0].x0 or 1))
    slope = median(slopes) if slopes and any(w.ocr for w in flat) else 0.0
    if abs(slope) > 0.15:
        slope = 0.0
    groups = []                                    # [y, height, words]
    for w in sorted(flat, key=lambda w: w.yc - slope * w.x0):
        y = w.yc - slope * w.x0
        for g in reversed(groups[-6:]):
            if abs(g[0] - y) < 0.45 * min(g[1], w.h) and 0.4 < w.h / g[1] < 2.5:
                g[2].append(w)
                g[0] = sum(v.yc - slope * v.x0 for v in g[2]) / len(g[2])
                break
        else:
            groups.append([y, w.h, [w]])
    for g in groups:
        rows.append(Row(page_no, sorted(g[2], key=lambda w: w.x0)))
    rows.sort(key=lambda r: (not r.flat, r.y))
    return _tight_cells(_tight_cells(rows))


def _tight_cells(rows):
    """In a narrow table the text of one cell can almost touch the next cell. Such a cell starts where cells of the rows
    around it start."""
    flat = [r for r in rows if r.flat]
    starts = []
    for r in flat:
        starts.append([r.x_at(m.end()) for m in re.finditer(GAP, r.text)])
    for i, r in enumerate(flat):
        near = [(abs(k - i), x) for k in range(max(i - 6, 0), min(i + 7, len(flat))) if k != i and abs(flat[k].y - r.y) < 9 * max(r.h, 8)
                for x in starts[k] if x is not None]
        found = False
        for v, w in zip(r.words, r.words[1:]):
            gap = w.x0 - v.x1
            if near and not w.cell and 0.28 * w.h < gap <= min(max(v.h, w.h), 14):
                same = [d for d, x in near if abs(x - w.x0) < (3 if w.ocr else 1.2)]
                if len(same) > 1 or same == [1]:
                    w.cell = found = True
        if found:
            rows[rows.index(r)] = r = Row(r.page, r.words)
            starts[i] = [r.x_at(m.end()) for m in re.finditer(GAP, r.text)]
    return rows


def _pixmap(page, dpi, turn=0, gray=False):
    m = pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(turn)
    pix = page.get_pixmap(matrix=m, colorspace=pymupdf.csGRAY if gray else pymupdf.csRGB, alpha=False)
    pix.set_dpi(dpi, dpi)
    return pix


def _array(pix):
    return np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, : pix.w * pix.n].reshape(pix.h, pix.w, pix.n)


def _bar_height(strip, y0, y1):
    """Follows the bars of a barcode up and down for as long as the pattern of stripes goes on."""
    dark = strip < (int(strip.min()) + int(strip.max())) / 2
    stripes = (dark[:, 1:] != dark[:, :-1]).sum(1)
    mid = min(max((y0 + y1) // 2, 0), len(stripes) - 1)
    need = 0.4 * np.median(stripes[max(mid - 3, 0):mid + 4])
    while y0 > 0 and stripes[max(y0 - 3, 0):y0].max() > need:
        y0 -= 1
    while y1 < len(stripes) - 1 and stripes[y1 + 1:y1 + 4].max() > need:
        y1 += 1
    return y0, y1


def barcodes(page):
    """Rectangles of all barcodes and QR codes, however they were drawn."""
    found = []
    gray = np.ascontiguousarray(_array(_pixmap(page, 200, gray=True))[:, :, 0])
    k = 72 / 200
    for code in zxingcpp.read_barcodes(gray):
        p = code.position
        pts = [p.top_left, p.top_right, p.bottom_left, p.bottom_right]
        x0, x1 = max(min(q.x for q in pts), 0), max(q.x for q in pts)
        y0, y1 = max(min(q.y for q in pts), 0), max(q.y for q in pts)
        if x1 - x0 > 1.3 * (y1 - y0):              # bars can be taller than the part that was read
            y0, y1 = _bar_height(gray[:, int(x0):int(x1) + 1], int(y0), int(y1))
        found.append(pymupdf.Rect(x0, y0, x1, y1) * k + (-4, -4, 4, 4))
    return found


def _ocr_once(page, turn, hide, dpi=OCR_DPI):
    pix = _pixmap(page, dpi, turn, gray=True)
    if not turn:
        for r in hide:                             # barcodes confuse the OCR
            q = pymupdf.IRect(r * (dpi / 72)) & pix.irect
            if not q.is_empty:
                pix.set_rect(q, (255,))
    clean = _without_lines(even(_array(pix)[:, :, 0]))
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.Pixmap(pymupdf.csGRAY, pix.w, pix.h, clean.tobytes(), False))
    pix.set_dpi(dpi, dpi)
    pdf = pix.pdfocr_tobytes(compress=False, language=LANGUAGES, tessdata=tessdata())
    doc = pymupdf.open("pdf", pdf)
    p = doc[0]
    w, h = (page.rect.width, page.rect.height) if turn in (0, 180) else (page.rect.height, page.rect.width)
    lines = list(_lines(p, True, (w / p.rect.width, h / p.rect.height)))
    _tighten(lines, clean, dpi)
    return lines


def _runs(dark, length):
    """Marks pixels that belong to a horizontal dark run of at least this length (small gaps allowed)."""
    thick = dark.copy()                            # tolerates a slightly tilted line
    thick[1:] |= dark[:-1]
    thick[:-1] |= dark[1:]
    if thick.shape[1] <= length:
        return np.zeros_like(dark)
    kind = np.int16 if thick.shape[1] < 32000 else np.int32
    total = np.cumsum(thick, axis=1, dtype=kind)
    full = np.zeros_like(dark)
    np.greater_equal(total[:, length:] - total[:, :-length], int(np.ceil(0.96 * length)), out=full[:, :-length])
    # Above and below a line there is paper. A row through the middle of blurred letters is no line.
    free = np.zeros_like(dark)
    free[9:-9] = ~(dark[:-18] | dark[18:])
    free = np.cumsum(free, axis=1, dtype=kind)
    full[:, :-length] &= free[:, length:] - free[:, :-length] > 0.5 * length
    busy = np.flatnonzero(full.any(1))             # most rows have no line at all
    out = np.zeros_like(dark)
    if len(busy):
        grown = np.cumsum(full[busy], axis=1, dtype=kind)
        near = grown.copy()
        near[:, length:] -= grown[:, :-length]
        out[busy] = (near > 0) & thick[busy]
    return out


def _without_lines(gray):
    """Paints table lines white. They are the main reason why OCR misreads table cells.
    This needs the full resolution: at half size it damages digits such as 1 and 7."""
    paper = int(np.median(gray[::4, ::4]))
    dark = gray < min(190, paper - 30)
    lines = _runs(dark, 75) | _runs(dark.T.copy(), 85).T
    out = gray.copy()
    if lines.any():
        for axis in (0, 1):                        # the soft edge of the line as well
            lines |= np.roll(lines, 1, axis) | np.roll(lines, -1, axis)
        out[lines] = paper
    return out


def _tighten(lines, img, dpi):
    """OCR gives every word the height of its whole line. This cuts the boxes down to the ink."""
    k = dpi / 72
    for words, _ in lines:
        for w in words:
            x0, x1 = max(int(w.x0 * k), 0), int(w.x1 * k) + 1
            y0, y1 = max(int(w.y0 * k), 0), int(w.y1 * k) + 1
            part = img[y0:y1, x0:x1]
            if part.size == 0 or y1 - y0 < 12:
                continue
            dark = part < min(150, int(np.median(part)) - 40)
            ink = dark.sum(1)
            ink[ink > 0.92 * part.shape[1]] = 0    # table lines
            on = np.flatnonzero(ink > max(1, 0.01 * part.shape[1]))
            if len(on) < 6:
                continue
            bands = np.split(on, np.flatnonzero(np.diff(on) > 6) + 1)
            best = max(bands, key=lambda b: ink[b].sum())
            top, bottom = (y0 + best[0] - 2) / k, (y0 + best[-1] + 3) / k
            if bottom - top < 4:
                continue
            w.y0, w.y1 = max(w.y0, top), min(w.y1, bottom)
            w.boxes = [(b[0], w.y0, b[2], w.y1) for b in w.boxes]


def _quality(lines):
    """(score, share) of plausible words: tells an upright page from a turned one."""
    words = [w.text for ws, flat in lines if flat for w in ws]
    good = [t for t in words if len(t) > 3 and t.isalpha() and re.search("[AEIOU]", fold(t))
            and not re.search("[a-zçğıöşü][A-ZÇĞİÖŞÜ]", t)]
    share = sum(map(len, good)) / max(sum(map(len, words)), 1)
    return len(good) * share, share


def ocr_lines(page, hide=(), turn=True):
    """OCR of the whole page. Returns (lines, turn): turn is 0 unless the scan lies on its side."""
    lines = _ocr_once(page, 0, hide)
    if not turn:
        return lines, 0
    score, share = _quality(lines)
    if score >= 5 and share > 0.4:
        return lines, 0
    pix = _pixmap(page, 50)
    if (_array(pix)[:, :, 0] < 128).mean() < 0.004:
        return lines, 0                            # nearly empty page
    best, turn, top = lines, 0, max(4, 1.5 * score)
    for t in (90, 270, 180):
        other = _ocr_once(page, t, hide)
        value = _quality(other)[0]
        if value > top:
            best, turn, top = other, t, value
    return best, turn


def text_turn(page):
    """Rotation that brings a page with sideways text upright (0 if it is upright)."""
    count = {0: 0, 90: 0, 180: 0, 270: 0}
    for block in page.get_text("dict", flags=0)["blocks"]:
        for line in block.get("lines", ()):
            dx, dy = line["dir"]
            n = sum(len(s["text"]) for s in line["spans"])
            count[0 if dx > 0.9 else 180 if dx < -0.9 else 270 if dy > 0.9 else 90 if dy < -0.9 else 0] += n
    best = max(count, key=count.get)
    return best if count[best] > 0.7 * sum(count.values()) and count[best] > 40 else 0


def picture_size(page):
    """(width, height) in points for a page that is one picture and has an unusual size, otherwise None.
    Phones and scanner apps often store a page of 3000 points, more than a metre. OCR would then see
    letters several times too large and read nothing."""
    page_long = max(page.rect.width, page.rect.height)
    share, _ = coverage(page)
    images = [(pymupdf.Rect(i["bbox"]), i) for i in page.get_image_info()]
    if share < 0.5 or not images:
        return None
    box, big = max(images, key=lambda x: x[0].get_area())
    dpi = max(big["width"], big["height"]) / max(box.width, box.height, 1) * 72
    if page_long <= 1300 and 150 <= dpi <= 600 or 600 <= page_long <= 900 and dpi <= 600:
        return None                                # a normal scan
    dots = page_long * dpi / 72
    new = min(max(min(dots * 72 / 110, 842), dots * 72 / OCR_DPI, 420), 1300)
    return page.rect.width * new / page_long, page.rect.height * new / page_long


def coverage(page):
    """Share of the page covered by images, and the images' rectangles."""
    area, rects = 0.0, []
    for info in page.get_image_info():
        r = pymupdf.Rect(info["bbox"]) & page.rect
        if r.is_empty or r.width < 25 or r.height < 12:
            continue
        rects.append(r)
        area += r.get_area()
    return min(area / page.rect.get_area(), 1.0), rects


def read_digital(page, page_no):
    return _rows(page_no, _lines(page))


def read_ocr(page, page_no, hide=(), turn=True, again=0):
    """turn=False: the page is known to be upright. again: resolution for a second look. In photos the OCR
    sometimes passes over whole lines that are perfectly readable; at another size it passes over other lines."""
    lines, turn = ocr_lines(page, hide, turn)
    if again and not turn:
        have = [w for words, _ in lines for w in words]

        def known(w):
            """The first look has something at this place, or the same word right beside it."""
            for v in have:
                wide, high = min(w.x1, v.x1) - max(w.x0, v.x0), min(w.y1, v.y1) - max(w.y0, v.y0)
                if wide > 0 and high > 0 and wide * high > 0.2 * (w.x1 - w.x0) * (w.y1 - w.y0):
                    return True
                if w.text == v.text and abs(w.x0 - v.x0) < w.h and abs(w.yc - v.yc) < 1.5 * w.h:
                    return True
            return False

        for words, flat in _ocr_once(page, 0, hide, again):
            words = [w for w in words if not known(w)]
            if words:
                lines.append((words, flat))
        return _without_dust(_rows(page_no, lines)), turn
    return _rows(page_no, lines), turn


def read_second(page, page_no, hide=()):
    """(rows, places with writing that could not be read) by the second reader, for a page that is upright."""
    dpi = round(min(max(2400 / max(page.rect.width, page.rect.height) * 72, 150), 400))
    pix, k = _pixmap(page, dpi), 72 / dpi
    lines, unclear = [], []
    for sure, corners, found in read_picture(Image.frombytes("RGB", (pix.w, pix.h), pix.samples)):
        xs, ys = [x * k for x, _ in corners], [y * k for _, y in corners]
        if sure < READABLE:
            unclear.append(pymupdf.Rect(min(xs), min(ys), max(xs), max(ys)) & page.rect)
            continue
        words = [Word("".join(c for c, _ in w), [tuple(v * k for v in box) for _, box in w], True) for w in found]
        words = [w for w in words if not inside(w, hide)]
        if words:
            lines.append((words, True))
    return _rows(page_no, lines), unclear


def _without_dust(rows):
    """Specks and the grain of the paper in a photo become single letters. They stood between a label and its value
    and between two lines of an address, which were then not taken for one."""
    out = []
    for row in rows:
        words = []
        for k, w in enumerate(row.words):
            size = sum(c.isalnum() for c in w.text)
            alone = all(n is None or max(n.x0 - w.x1, w.x0 - n.x1) > w.h
                        for n in (row.words[k - 1] if k else None, row.words[k + 1] if k + 1 < len(row.words) else None))
            dust = size < 3 and alone and w.text not in ":" or size < 2 and len(w.text) == 2 and w.text[0] in "(—_"
            if not dust or fold(w.text).strip(".:") in SHORT:
                words.append(w)
        if len(words) == len(row.words):
            out.append(row)
        elif any(c.isalnum() for w in words for c in w.text):
            out.append(Row(row.page, words, row.flat))
    return out


def inside(word, rects):
    p = pymupdf.Point((word.x0 + word.x1) / 2, word.yc)
    return any(p in r for r in rects)


def unreadable(page, rows):
    """A page with ink but hardly a readable word: handwriting, a photo, a very poor scan."""
    words = [w.text.strip(".,:;()'\"") for r in rows for w in r.words]
    good = [t for t in words if re.search(r"\d{3}", t) or len(t) > 3 and t.isalpha() and re.search("[AEIOU]", fold(t))]
    if len(good) >= 5 and sum(map(len, good)) > 0.3 * sum(map(len, words)):
        return False
    gray = _array(_pixmap(page, 50, gray=True))[:, :, 0].astype(np.int16)
    return bool((abs(gray - np.median(gray)) > 60).mean() > 0.004)
