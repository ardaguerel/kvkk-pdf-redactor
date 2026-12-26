"""Opens a PDF, finds personal data, writes the taped copy and checks that copy."""
import os
import re
from dataclasses import dataclass

import pymupdf

from . import rules as R
from .detect import Detector, Hit, unite, Options
from .pages import LOCK, picture_size
from .pictures import TYPES, picture_pages, read_picture
from .pool import Inline
from .work import Task, check_page, read_page, tapes, write_page


class NeedPassword(Exception):
    pass


class NoAccess(Exception):
    """The copy cannot be written to this folder."""


@dataclass
class Result:
    path: str
    ok: bool
    left: list                  # [(page number from 1 or 0, what, masked text)]
    images: int                 # pages written as images


class Job:
    def __init__(self, path, password=None, pool=None):
        """pool: where the pages are worked on, see pool.py. Default: one after the other."""
        self.path, self.pool = path, pool or Inline()
        self.folder = os.path.dirname(os.path.abspath(path))        # where the copy goes
        picture = read_picture(path) if path.lower().endswith(TYPES) else None
        with LOCK:
            self._open(picture_pages(picture) if picture else pymupdf.open(path), password)

    def _open(self, doc, password):
        if doc.needs_pass and not doc.authenticate(password or ""):
            raise NeedPassword(self.path)
        if not doc.is_pdf:
            doc = pymupdf.open("pdf", doc.convert_to_pdf())
        self.notes = self._hidden(doc)
        self.signed = doc.get_sigflags() > 0
        # From here on we work on a flat copy: layers shown, comments and form fields part of the page.
        doc.xref_set_key(doc.pdf_catalog(), "OCProperties", "null")
        doc.bake(annots=True, widgets=True)
        for page in doc:
            if page.rotation:
                page.remove_rotation()
        for n in range(len(doc)):
            size = picture_size(doc[n])
            if size:                               # a photo or scan with a wrong size: put it on a normal page
                source = pymupdf.open("pdf", self._single(doc, n))
                doc.delete_page(n)
                page = doc.new_page(n, width=size[0], height=size[1])
                page.show_pdf_page(page.rect, source, 0)
        self.data = doc.tobytes(garbage=3)
        doc.close()
        self.doc = pymupdf.open("pdf", self.data)
        self.info = []
        self.hits = []
        self.manual = []
        self.empty = []
        self.detector = None
        self.written = set()

    @staticmethod
    def _hidden(doc):
        """What the file carries besides its pages: {name: count}"""
        out = {}
        meta = [v for k, v in (doc.metadata or {}).items()
                if k in ("title", "author", "subject", "keywords", "creator", "producer") and v]
        if meta or doc.get_xml_metadata():
            out["properties"] = max(len(meta), 1)
        if doc.get_toc():
            out["bookmarks"] = len(doc.get_toc())
        if doc.embfile_count():
            out["attachments"] = doc.embfile_count()
        notes = sum(1 for p in doc for _ in p.annots())
        if notes:
            out["comments"] = notes
        fields = sum(1 for p in doc for _ in p.widgets())
        if fields:
            out["form fields"] = fields
        if doc.get_ocgs():
            out["layers"] = len(doc.get_ocgs())
        links = sum(len(p.get_links()) for p in doc)
        if links:
            out["links"] = links
        return out

    def __len__(self):
        return len(self.doc)

    # ------------------------------------------------------------ find

    def read(self, progress=lambda done, total: True):
        """Reads all pages. OCR only where it is needed. progress may return False to cancel."""
        total = len(self.doc)
        done = self.pool.run(read_page, ((self._single(self.doc, n), n) for n in range(total)), total, progress)
        if done is None:
            return False
        with LOCK:
            for n, (_, page) in enumerate(done):
                if page:                           # it was turned upright
                    self.doc.delete_page(n)
                    self.doc.insert_pdf(pymupdf.open("pdf", page), start_at=n)
            self.info = [info for info, _ in done]
        return True

    @staticmethod
    def _single(doc, n):
        with LOCK:
            one = pymupdf.open()
            one.insert_pdf(doc, from_page=n, to_page=n)
            return one.tobytes()

    def find(self, options=None):
        """Applies the rules. Quick, so it can be repeated after every change of the options."""
        self.options = options or Options()
        old = {h.key(): h.tape for h in self.hits if getattr(h, "changed", False)}
        self.detector = Detector(self.options)
        self.hits = unite(self.detector.run([p.rows for p in self.info] + [p.second for p in self.info]),
                          {id(r) for p in self.info for r in p.second})
        self.empty = self.detector.empty           # labels without a readable value: the user has to look
        for n, p in enumerate(self.info):
            for r in p.codes:
                self.hits.append(Hit(n, R.BARCODE, "", [r], self.options.barcodes,
                                     "" if self.options.barcodes else "option off"))
        for h in self.hits:
            if h.key() in old:
                h.tape, h.changed = old[h.key()], True
        return self.hits

    def open_labels(self):
        """Labels whose value was not found and that are not covered by a tape next to them."""
        out = []
        for n, kind, r in self.empty:
            right = pymupdf.Rect(r.x0, r.y0, r.x1 + 160, r.y1)
            below = pymupdf.Rect(r.x0 - 4, r.y0, r.x1 + 20, r.y1 + 38)
            if kind == R.HALF:
                right, below = r + (-4, -14, 90, 14), r   # the missing half stands beside, above or below
            same = {R.MANUAL, kind} | ({R.PATIENT, R.MAYBE, R.WORD} if kind in (R.PATIENT, R.NAME, R.RELATIVE) else set())
            if not any(h.kind in same and (h.rects[0].intersects(right) or h.rects[0].intersects(below))
                       for h in self.all_hits(n)) and \
                    not any(m == n and k == kind and q.intersects(r) for m, k, q in out):       # by both readers
                out.append((n, kind, r))
        return out

    def unclear(self):
        """Writing that could not be read, such as a signature or a word under a pen."""
        return [(n, "unclear", r) for n, p in enumerate(self.info) for r in p.unclear
                if not any(h.tape and (h.rects[0] & r).get_area() > 0.5 * r.get_area() for h in self.all_hits(n))]

    def add_box(self, page, rect):
        h = Hit(page, R.MANUAL, "", [pymupdf.Rect(rect)], True, "drawn")
        self.manual.append(h)
        return h

    def all_hits(self, page=None):
        return [h for h in self.hits + self.manual if page is None or h.page == page]

    # ------------------------------------------------------------ tape

    def tapes(self, n):
        return tapes(self.all_hits(n), self.doc[n].rect)

    def _tasks(self, doc, flatten=False):
        d = self.detector
        known = {"people": d.people, "dates": d.dates, "numbers": d.numbers, "doctors": d.doctors}
        for n in range(len(doc)):
            yield (Task(n, self._single(doc, n), self.info[n], self.all_hits(n), self.options, known, flatten),)

    def stem(self):
        """(file name without ending, whether something was left out): taped names and numbers do not
        stay in the name of the copy. "Ayşe Yılmaz epikriz" -> "epikriz" """
        name = os.path.splitext(os.path.basename(self.path))[0]
        kinds = (R.PATIENT, R.RELATIVE, R.MAYBE, R.WORD, R.ID, R.RECORD, R.PROTOCOL, R.PHONE)
        secret = {w for h in self.all_hits() if h.tape and h.text and h.kind in kinds
                  for w in re.findall(r"[^\W_]+", R.fold(h.text)) if len(w) >= 3}
        if not secret:
            return name, False
        words = "|".join(sorted(map(re.escape, secret), key=len, reverse=True))
        # whole words, words written together (AyşeYılmaz), and an ending such as 'ın
        found = re.compile(rf"(?<![^\W_])(?:{words})+(?:'[^\W\d_]{{1,5}})?(?![^\W_])|(?<!\d)(?:{words})(?!\d)(?<=\d)")
        spans = [m.span() for m in found.finditer(R.fold(name))]
        if not spans:
            return name, False
        out, end = "", 0
        for x, y in spans:
            out, end = out + name[end:x], y
        out = re.sub(r"[(\[]\W*[)\]]", "", out + name[end:])
        out = re.sub(r"([ _\-.,])[ _\-.,]+", r"\1", out).strip(" _-.,")
        return out, True

    def target(self, label="redacted", bad="NOT-SAFE"):
        """(path for a good copy, path for a copy that failed the check): same folder, same name, plus the
        label. When a name was left out, a number keeps the copies of two patients apart."""
        name, shorter = self.stem()
        name = name or ("document" if label == "redacted" else "belge")
        n = 1
        while True:
            base = os.path.join(self.folder, name if n == 1 else f"{name} {n}")
            pair = f"{base}_{label}.pdf", f"{base}_{label}_{bad}.pdf"
            if not shorter or not any(os.path.exists(p) and p not in self.written for p in pair):
                return pair
            n += 1

    def save(self, flatten=False, progress=lambda done, total: True, strict=False, label="redacted", bad="NOT-SAFE"):
        """Writes the copy and checks it. The original is never touched. If the check finds something,
        the name also gets the word in bad. strict: labels without a readable value count as a problem too."""
        pages = len(self.doc)
        final, failed = self.target(label, bad)
        tmp = final[:-4] + ".tmp"
        try:                                       # better now than after a long wait
            with open(tmp, "wb"):
                pass
            os.remove(tmp)
        except OSError as e:
            raise NoAccess(self.folder) from e
        done = self.pool.run(write_page, self._tasks(self.doc, flatten), pages, lambda d, t: progress(d, 2 * pages))
        if done is None:
            return None
        with LOCK:
            out = pymupdf.open()
            for data, _ in done:
                out.insert_pdf(pymupdf.open("pdf", data), annots=False, links=False, widgets=False)
            out.set_metadata({})
            out.save(tmp, garbage=4, deflate=True, clean=True)
            out.close()
        try:
            left = self.verify(tmp, lambda d, t: progress(pages + d, 2 * pages))
            if left is None:
                return None
            if strict:
                left += [(n + 1, "no value", kind) for n, kind, _ in self.open_labels()]
                left += [(n + 1, "coarse", "") for n, p in enumerate(self.info) if p.coarse]
                left += [(n + 1, "print_only", "") for n, p in enumerate(self.info) if p.print_only]
                left += [(n + 1, "unread", "") for n, p in enumerate(self.info) if p.unread]
            path, other = (failed, final) if left else (final, failed)
            os.replace(tmp, path)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        if other in self.written and os.path.exists(other):
            os.remove(other)                       # no outdated result next to the new one
            self.written.discard(other)
        self.written.add(path)
        return Result(path, not left, left, sum(picture for _, picture in done))

    def verify(self, path, progress=lambda done, total: True):
        """Reads the finished file from scratch. Returns what was found, or None if cancelled."""
        with LOCK:
            doc = pymupdf.open(path, filetype="pdf")
            left = [(0, what, str(count)) for what, count in self._hidden(doc).items()]
        try:
            done = self.pool.run(check_page, self._tasks(doc), len(doc), progress)
        finally:
            with LOCK:
                doc.close()
        return None if done is None else sorted({x for page in done for x in page} | set(left))
