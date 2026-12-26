"""Finds personal data in the rows of a document. Works on text only, never on the PDF itself."""
import re
from dataclasses import dataclass, field
from datetime import date

from . import flow, places, rules as R
from .names import (FAMILY_FIRST, FOREIGN, KURDISH, OLD_TURKISH, ONE_WORD, SYLLABLE_WORDS, TITLE_BEFORE, TITLE_BEHIND, TURKISH,
                    WORLD_FIRST, WORLD_FIRST_TOO, WORLD_LAST, asian_given)
from .pages import GAP


MOHAMMAD = ("MD", "MST", "MOHD")
STOPS = places.PROVINCES - places.WORDS_TOO | places.MONTHS        # these do not go on with a name
MARK = re.compile(r"\s*\.?\s*(?:\([^)]*\))?\s*(?:[a-zıo]\s*)?[:;=|>]")
SURNAMES = R.FAMILY_NAMES | FAMILY_FIRST
OWN_FIRST = R.FIRST_NAMES - WORLD_FIRST - {*FOREIGN} | {*TURKISH, *KURDISH}         # names from Turkey
CELL = re.compile(rf"(?:(?<={GAP})|^)\S")          # start of a table cell
# what may stand between a label and its value; scans add stray marks and single letters
MASKED = re.compile(r"(?=[\d \-]*[Xx*•#]{2})[\dXx*•#]+(?:[ \-][\dXx*•#]+)*")
FILLER = re.compile(r"\s*(?:\([^)]*\))?[\s:;.=|#\-–_]*")
FILLER_OCR = re.compile(r"(?:\s|\([^)]{0,30}\)|[^\w\s+(]|\((?!\d)|\b[a-zı](?=[\s:;|>(]|$))*")


@dataclass
class Options:
    protocol_no: bool = True        # tape hospital "Protokol No" (study codes always stay)
    unlabelled_names: bool = True   # tape "First Last" without a label, using the first-name list
    addresses: bool = True          # tape addresses. Those of hospitals and companies always stay
    barcodes: bool = True
    keep: list = field(default_factory=list)    # names or codes that must stay visible
    tape: list = field(default_factory=list)    # extra words to tape


@dataclass
class Hit:
    page: int
    kind: str
    text: str
    rects: list
    tape: bool = True
    why: str = ""
    row: object = None
    a: int = 0
    b: int = 0

    def key(self):
        r = self.rects[0]
        return self.page, self.kind, round(r.x0), round(r.y0), round(r.x1)


@dataclass
class Person:
    tokens: tuple
    titled: bool = False


def _tokens(text):
    return tuple(m.group() for m in re.finditer(r"[^\W_]+", R.fold(text)))


def unite(hits, second):
    """The two readers find mostly the same. Keeps one box for each place. second: ids of the rows of the second reader."""
    def rank(h):
        return h.row is not None and id(h.row) in second, not h.tape, -h.rects[0].get_area()

    out = []
    for h in sorted(hits, key=rank):
        if h.row is None or id(h.row) not in second:
            out.append(h)
            continue
        r, add = h.rects[0], True
        for k in [k for k in out if k.page == h.page and k.rects[0].intersects(r)]:
            q = k.rects[0]
            share = (q & r).get_area() / max(min(q.get_area(), r.get_area()), 1)
            if share < 0.5:
                continue
            staff = (k.kind == R.DOCTOR and h.kind == R.MAYBE, h.kind == R.DOCTOR and k.kind == R.MAYBE)
            if staff[0] or not staff[1] and (k.tape and not h.tape or k.tape == h.tape and r.width < 1.15 * q.width):
                add = False                        # known already. A title read by one of them is enough for a doctor
                break
            out.remove(k)                          # the second one saw more
        if add:
            out.append(h)
    out.sort(key=lambda h: (h.page, h.rects[0].y0, h.rects[0].x0))
    return out


class Detector:
    def __init__(self, options=None):
        self.o = options or Options()
        self.people = {}            # tokens -> Person
        self.doctors = set()        # token tuples that stay visible
        self.dates = set()          # birth dates as digits, day first
        self.numbers = {}           # digits -> kind
        self.found = {}
        self.black = []             # tape already on the page (only when a finished file is checked)
        self.empty = []             # [(page, kind, rect)]: labels whose value could not be read
        self.keep = [t for t in map(_tokens, self.o.keep) if t]
        self.extra = [t for t in map(_tokens, self.o.tape) if t]
        self.keep_flat = {"".join(t) for t in self.keep}
        for t in self.keep:
            if len(t) > 1 and all(x.isalpha() for x in t):
                self.doctors.add(t)

    # ------------------------------------------------------------ public

    def run(self, rows_by_page, below=True):
        """rows_by_page: list (one per page) of lists of Row. Returns hits, page by page."""
        labelled = []
        for rows in rows_by_page:
            for i, row in enumerate(rows):
                row.__dict__.pop("_protect", None)
                row.__dict__.pop("_kept", None)
                row.__dict__.pop("_place", None)
                row._next = rows[i + 1] if i + 1 < len(rows) else None
            for i, row in enumerate(rows):
                labelled += self._labelled(rows, i, below)
        self.cells = [flow.pieces(rows, self.labels) for rows in rows_by_page]        # which line goes on where?
        hits = labelled + [h for rows, cells in zip(rows_by_page, self.cells) for h in self._addresses(rows, cells, labelled)]
        for rows in rows_by_page:                  # staff named with a title or role stay visible everywhere
            for i, row in enumerate(rows):
                for s, e, how in self._doctor_spans(row, rows[i - 1] if i else None):
                    name = tuple(t.f for t in row.tokens[s:e])
                    if how != "known" and 2 <= len(name) <= 3 and not {x.f for x in row.tokens[e:e + 3]} & R.PLACE_WORDS:
                        self.doctors.add(name)
        seams = [w for cells in self.cells for w in self._seams(cells)]
        for w, at in seams:                        # Dr. Nurten | Deneme
            for s, e, how in self._doctor_spans(w, None):
                if how != "known" and 2 <= e - s <= 3 and w.tokens[s].a < at <= w.tokens[e - 1].a and self._goes_on(w, at):
                    self.doctors.add(tuple(t.f for t in w.tokens[s:e]))
        self.found = {}
        for h in labelled:
            self.found.setdefault(id(h.row), []).append(h)
        for rows in rows_by_page:
            for i, row in enumerate(rows):
                hits += self._row(row, rows[i - 1] if i else None, rows[max(i - 2, 0):i + 3])
        hits, wrapped = self._over_seams(seams, hits)
        hits += self._family_names(rows_by_page, hits, wrapped)
        for rows in rows_by_page:
            hits += self._name_lists(rows, hits)
        return self._merge(hits)

    def _addresses(self, rows, cells, labelled):
        """Addresses without a label. Names inside them, as in Aziz Sancar Cad., are not those of a person."""
        out, taken = [], {}
        for h in labelled:
            if h.kind == R.ADDRESS:
                taken.setdefault(id(h.row), []).append((h.a, h.b))
        people = {id(h.row) for h in labelled if h.kind in (R.PATIENT, R.RELATIVE) and h.tape}
        people |= {id(row) for row in rows if self._starts_with_name(row)}
        found = places.find(rows, self.labels, people, cells, self.o.addresses)
        for row in rows:
            for p in found.get(id(row), ()):
                row.__dict__.setdefault("_place", []).append((p.a, p.b))
                if any(a < p.b and b > p.a for a, b in taken.get(id(row), ())):
                    continue
                tape = p.whole and p.own and self.o.addresses
                if p.whole and not tape:           # "Fatma Deneme Lale Sok. No: 4": the name must not stay
                    t = [x for x in row.tokens if p.a <= x.a < p.b]
                    n = next((i for i, x in enumerate(t) if x.f in places.TURKISH_STREET), 0)
                    if n > 2 and t[0].f in R.FIRST_NAMES and all(x.f.isalpha() for x in t[:n]) and self.o.unlabelled_names:
                        out += self._hit(row, t[0].a, t[1].b, R.MAYBE)
                        p.a = t[2].a
                out += self._hit(row, p.a, p.b, R.ADDRESS, tape, "" if tape else "street" if not p.whole else
                                 "option off" if p.own else "address of an institution")
        return out

    @staticmethod
    def _starts_with_name(row):
        t = row.tokens
        k = next((i for i, x in enumerate(t) if x.f not in R.POLITE), 0)
        cut = re.search(rf"[,;:]|{GAP}", row.text)
        return len(t) > k + 1 and t[k].cap and t[k + 1].cap and t[k].f in R.FIRST_NAMES and \
            not {x.f for x in t if x.a < (len(row.text) if cut is None else cut.start())} & (places.INSTITUTION | R.PLACE_WORDS)

    @staticmethod
    def _in_place(row, i):
        """Is token i part of an address or the name of a street?"""
        return any(a <= row.tokens[i].a < b for a, b in row.__dict__.get("_place", ()))

    @classmethod
    def _place_after(cls, row, a, b):
        """Is there a word such as Hastanesi right behind a name? Not behind a comma or in an address of its own."""
        t, k = row.tokens, a
        while k < min(b, len(t)):
            if cls._in_place(row, k) or k and re.search(rf"[,;]|{GAP}", row.text[t[k - 1].b:t[k].a]):
                return False
            place = t[k].f in R.PLACE_WORDS or len(t[k].f) > 7 and t[k].f.startswith(R.PLACE_START)
            if place and (t[k].cap or t[k].f in R.STREET_WORDS):
                return True
            if t[k].f.isalpha() and not t[k].cap and (t[k].f not in R.PLACE_MIDDLE or k and t[k - 1].f not in R.PLACE_MIDDLE):
                return False                       # Ayşe Yılmaz in the clinic
            b += t[k].f in R.PLACE_MIDDLE          # Fatih Sultan Mehmet Eğitim ve Araştırma Hastanesi
            k += 1
        return False

    # ------------------------------------------------------------ over the end of a line

    @staticmethod
    def _seams(cells):
        """[(the words around the end of a line, where the next line starts)]"""
        for p in cells:
            for m in re.finditer(GAP, p.row.text[p.a:p.b]):                # a paragraph with wide gaps between its words
                w = flow.Joined([flow.ends(flow.part(p, p.a, p.a + m.start()), False, 7), flow.ends(flow.part(p, p.a + m.end(), p.b), True, 9)])
                yield Detector._known_places(w), w.seams[0][0]
            if p.next:
                w = flow.Joined([flow.ends(p, False, 7), flow.ends(p.next, True, 9)])
                yield Detector._known_places(w), w.seams[0][0]

    @staticmethod
    def _known_places(w):
        w._place = []
        for t in w.tokens:
            n, k = w.origin[t.a]
            if any(a <= k < b for a, b in w.pieces[n].row.__dict__.get("_place", ())):
                w._place.append((t.a, t.b))
        return w

    @staticmethod
    def _goes_on(w, at):
        """Does a name go on in the next line? Yes in a paragraph, if the line was full. Otherwise the next line has to
        look like the rest of a name."""
        if w.seams[0][1] or w.pieces[0].row is w.pieces[1].row:
            return True
        t = w.pieces[1].words()
        above = w.pieces[0].words()
        if w.text.isupper() and any(len(x.f) < 5 and x.f not in OWN_FIRST for x in above[-1:] + t[:1]):
            return False                           # a list of abbreviations
        known = t[0].f in SURNAMES or t[0].f in R.FIRST_NAMES or R.surname(t[0].f)
        rest = w.pieces[1].row.text[w.pieces[1].a:w.pieces[1].b]
        if len(t) > 1 and t[0].cap and t[0].f.isalpha() and t[0].f not in R.NOT_NAME and not t[1].cap and len(above) > 1:
            return True                            # "Sayın Ayşe | Deneme, randevunuz"
        return len(t) < 3 and all(x.cap and x.f.isalpha() and x.f not in R.NOT_NAME for x in t) and not re.search(r"[:;()]", rest) and \
            (known or len(above) > 1 or above[0].f in OWN_FIRST) or \
            known and not (len(t) > 1 and t[0].cap and t[1].cap and t[0].f in R.FIRST_NAMES and len(above) > 1)

    def _over_seams(self, seams, hits):
        """Names whose first part stands at the end of a line and the rest in the next one."""
        out, wrapped = [], []
        for w, at in seams:
            for h in self._names(w, None):
                place = not h.tape and h.why in ("place name?", "part of a place name")
                if not (h.a < at < h.b or place and h.b <= at and w.seams[0][1]):
                    continue
                left = [t for t in w.tokens if h.a <= t.a < at]
                right = [t for t in w.tokens if at <= t.a < h.b]
                if h.kind != R.PATIENT and not (place and w.seams[0][1]):
                    if not left or not right or not self._goes_on(w, at) or right[0].f in STOPS:
                        continue
                    if len(left) == 1 and not w.seams[0][1] and left[0].f not in R.FIRST_NAMES and len(left[0].f) > 1 and \
                            not R.surname(right[-1].f):
                        continue                   # Leopardstown | Dublin
                    done = len(left) > 1 and (left[-1].f in WORLD_LAST or R.surname(left[-1].f))
                    if done and not (right[0].f in SURNAMES or R.surname(right[0].f)):
                        continue                   # the name was complete
                parts = w.split(h.a, h.b)
                if not h.tape:                     # a doctor, or the name of a hospital: nothing of it is taped
                    hits = [k for k in hits if not (k.kind == R.MAYBE and k.tape and any(
                        k.row is r and k.a < b and k.b > a for r, a, b in parts))]
                elif len(left) + len(right) > 1:
                    wrapped.append(tuple(t.f for t in left + right))
                for row, a, b in parts:
                    out += self._hit(row, a, b, h.kind, h.tape, h.why)
        return hits + out, wrapped

    def _family_names(self, rows_by_page, hits, wrapped=()):
        """The surname alone, if the full name was found without a label somewhere else in the file."""
        names, seen, out, people = set(), {}, [], list(wrapped)
        for h in hits:
            seen.setdefault(id(h.row), []).append((h.a, h.b))
            words = _tokens(h.text)
            if h.kind == R.MAYBE and h.tape and len(words) > 1:
                people.append(words)
        for words in people:                       # also if a doctor has the same surname, but not for the doctor
            if not any(set(words) <= set(d) or set(d) <= set(words) for d in self.doctors):
                names |= {w for w in words[1:] if len(w) > 3 and w not in R.NOT_NAME and w not in R.THINGS and w not in STOPS and (
                    R.surname(w) or w in WORLD_LAST or w == words[-1] and len(words) < 4 and words[0] in OWN_FIRST)}
        for row in (r for rows in rows_by_page for r in rows if names):
            t = row.tokens
            for i, tok in enumerate(t):
                if tok.f in names and tok.cap and not self._in_place(row, i) and not self._place_after(row, i + 1, i + 4) and \
                        not any(a <= tok.a < b for a, b in seen.get(id(row), ())):
                    out += self._hit(row, tok.a, self._end(row, i), R.MAYBE)
        return out

    def _name_lists(self, rows, hits):
        """Single names in a column, side by side, or after each other: "Ayşe, Mehmet and Luke". A first name on its
        own could be any word, but among other names it is one, and so are the words between them."""
        words, kept = [], [(id(h.row), h.a, h.b) for h in hits if not h.tape or h.kind == R.ADDRESS]
        for n, row in enumerate(rows):
            t, cells = row.tokens, []
            for i, tok in enumerate(t):            # the tokens of every cell
                if not i or GAP in row.text[t[i - 1].b:tok.a]:
                    cells.append([])
                cells[-1].append(tok)
            line = []
            for c in cells:
                while len(c) > 1 and (c[0].f.isdigit() or row.ocr and len(c[0].f) < 3):          # "1. Ayşe", "• Ayşe"
                    c = c[1:]
                one, last = c[0], c[-1]
                fits = len(c) < 3 and one.f.isalpha() and len(one.f) > 1 and (one.cap or row.ocr and len(one.f) > 2) and \
                    (one is last or last.cap and last.f.isalpha() and row.text[one.b:last.a] == " ") and \
                    not {one.f, last.f} & R.NOT_NAME and "@" not in row.text and \
                    not any(k == id(row) and a < last.b and b > one.a for k, a, b in kept)
                line.append((row, one, row.rect(one.a, last.b), n, last) if fits else None)
            words.append(line)

        def share(group, first, known, least=2):
            """Are enough of these words names?"""
            f = [w[1].f for w in group]
            sure = sum(x in R.FIRST_NAMES for x in f)
            some = sum(x in R.FIRST_NAMES or x in WORLD_FIRST_TOO or x in R.FAMILY_NAMES or bool(R.surname(x)) for x in f)
            return len(f) > 2 and sure >= max(least, first * len(f)) and some >= known * len(f)

        columns, found = [], []
        for w in (w for line in words for w in line if w and w[0].flat):
            r, fit = w[2], []
            for col in columns:
                q = col[-1][2]
                high = max(q.height, r.height)
                if 0 < (r.y0 + r.y1 - q.y0 - q.y1) / 2 < 3.5 * high and \
                        (abs(r.x0 - q.x0) < 1.5 * high or abs(r.x0 + r.x1 - q.x0 - q.x1) < 2 * high):
                    fit.append(col)
            if fit:
                max(reversed(fit), key=len).append(w)                  # not to a single word that happens to stand there
            else:
                columns.append([w])
        for col in columns:
            if share(col, 0.35, 0.6):
                found += col
        lines = {w[3] for w in found}
        for col in columns:                        # a column of rarer names beside a list
            if lines and sum(w[3] in lines for w in col) > 0.5 * len(col) and share(col, 0.15, 0.4, 1):
                found += col
        rows_of_lists = {w[3] for w in found}
        found += [w for line in words for w in line if w and w[3] in rows_of_lists and w[1].f in R.FIRST_NAMES]
        for line in words:                         # side by side
            run = []
            for w in line + [None]:
                if w:
                    run.append(w)
                    continue
                if share(run, 0.35, 0.6):
                    found += run
                run = []
        for row in rows:                           # in a sentence
            t, run = [x for x in row.tokens if x.f not in ("VE", "AND", "ILE", "UND")], []
            for i, tok in enumerate(t):
                if run and not re.fullmatch(r"\s*(?:,|;|/|&|,?\s*\b(?:ve|and|ile|und)\b)\s*", row.text[t[i - 1].b:tok.a]):
                    found += run if share(run, 0.35, 0.6) else []
                    run = []
                if tok.cap and tok.f.isalpha() and len(tok.f) > 2 and tok.f not in R.NOT_NAME:
                    run.append((row, tok, None, 0, tok))
                else:
                    found += run if share(run, 0.35, 0.6) else []
                    run = []
            found += run if share(run, 0.35, 0.6) else []
        out, tape = [], self.o.unlabelled_names
        for row, tok, _, _, last in {(id(w[0]), w[1].a): w for w in found}.values():
            out += self._hit(row, tok.a, self._end(row, row.tokens.index(last)), R.MAYBE, tape, "" if tape else "option off")
        return out

    # ------------------------------------------------------------ helpers

    def _hit(self, row, a, b, kind, tape=True, why=""):
        while a < b and not row.text[a].strip():
            a += 1
        while b > a and (not row.text[b - 1].strip() or row.text[b - 1] in ",;:"):
            b -= 1
        r = row.rect(a, b)
        if r is None:
            return []
        text = row.text[a:b]
        if "".join(_tokens(text)) in self.keep_flat:
            tape, why = False, "keep"
        return [Hit(row.page, kind, text, [r], tape, why, row, a, b)]

    @staticmethod
    def labels(row):
        """Labels in a row, left to right, longest first:
        [(first token, last token + 1, kind, start, end, marked, wrapped)]
        marked: followed by a colon or similar. wrapped: goes on in the next line of its table cell."""
        if "_labels" in row.__dict__:
            return row._labels
        out, i, t = [], 0, row.tokens
        while i < len(t):
            best, joined = None, ""
            for k in range(i, min(i + 7, len(t))):
                if k > i and (GAP in row.text[t[k - 1].b:t[k].a] or ":" in row.text[t[k - 1].b:t[k].a]):
                    break
                joined += t[k].f
                after = row.text[t[k].b:]
                marked = bool(MARK.match(after))
                found = R.find_label(joined, row.ocr)
                if after.lstrip()[:1] == "#":      # "Medical Record #: 123" is "Medical Record No: 123"
                    with_no = R.find_label(joined + "NO", False)
                    found = (with_no[0], with_no[1] - 1, True) if with_no else found
                    marked = bool(MARK.match(after.replace("#", "", 1)))
                if found:
                    kind, words, exact = found
                    alone = words == 1 and not marked and (len(t) > 4 or after.strip() and not after.startswith(GAP))
                    if alone and kind in (R.PHONE, R.PROTOCOL, R.RECORD, R.ID) and after.startswith(GAP) and \
                            (not i or GAP in row.text[t[i - 1].b:t[i].a]) and len(R.digits_of(after.split(GAP)[1])) >= 5:
                        alone = False              # "Telefon | 0212 ..." in a table with several columns
                    if alone and joined in R.SHORT_NUMBERS and re.match(r"\W{0,3}(?:\w-?)?\d(?:[ \-./]?\d){4}", after):
                        alone = False              # "the patient (MRN 904-82-1175) was seen"
                    if joined in R.COLON:
                        alone = not Detector._short_label(row, i, k, joined, marked)
                    if joined.endswith("INGPHYSICIAN") and not marked:
                        alone = True               # "the treating physician decides"
                    if joined == "FULLNAME" and not marked and k + 1 < len(t) and t[k + 1].f in ("OF", "AND"):
                        alone = True               # "disclose the full name of the investigator"
                    size = len(joined) + (0.5 if exact else 0)
                    if not alone and (best is None or size > best[0]):
                        best = (size, k + 1, kind, marked, False)
                first = joined
                if row.ocr and first not in R.LABEL_SPLIT and first[-1] in "OI":
                    first = first[:-1]             # a stray circle or line behind the word
                if first in R.LABEL_SPLIT and (marked or len(t) > k - i + 1):
                    below = Detector._below_text(row, t[i])
                    for rest, kind in R.LABEL_SPLIT[first]:
                        size = len(joined) + len(rest) + 0.5
                        if any(x == rest for x in below) and (best is None or size > best[0]):
                            best = (size, k + 1, kind, marked, True)
            if best:
                e = best[1]
                out.append((i, e, best[2], t[i].a, t[e - 1].b, best[3], best[4]))
                i = e
            else:
                i += 1
        row._labels = out
        return out

    @staticmethod
    def _short_label(row, i, k, joined, marked):
        """"Adı:" is a label, but not in "Hastane Adı:". Without a colon only the heading "Adı | Soyadı" counts."""
        t = row.tokens
        left = row.text[:t[i].a]
        free = not left.strip() or left.endswith(GAP) or bool(re.search(r"[|/;,.)\d]\s*$", left))
        if joined in R.PARTS and not free:         # "Ad: X Soyad: Y" with a narrow gap
            free = any(x.f in R.PARTS or x.f == "NAME" for x in t[:i]) and joined not in ("ADI", "AD", "NAME")
        if marked or not free:
            return marked and free
        if joined in R.PARTS and Detector._repeated(row, joined):
            return True                            # First Name | First Name | First Name: cards side by side
        if joined not in R.PARTS or not (row.text[t[k].b:].startswith(GAP) or k + 1 == len(t)):
            return False
        cells = {"".join(R.fold(c).split()) for c in row.text.split(GAP) if c}
        return bool(cells & {"SOYADI", "SOYAD", "SOYISIM", "SURNAME", "LASTNAME", "FAMILYNAME"}) and \
            bool(cells & {"ADI", "AD", "ISIM", "NAME", "FIRSTNAME", "GIVENNAME"})

    @staticmethod
    def _repeated(row, joined):
        return sum("".join(R.fold(c).split()) == joined for c in row.text.split(GAP)) > 1

    @staticmethod
    def _below_text(row, first):
        """Texts that start directly below a token, for labels that wrap: ["NO", "NOXYZ", ...]"""
        nx = row.__dict__.get("_next")
        x = row.x_at(first.a)
        if nx is None or not (row.flat and nx.flat) or x is None or not 0 < nx.y - row.y < 2.2 * row.h:
            return []
        for j, tok in enumerate(nx.tokens):
            if abs((nx.x_at(tok.a) or 0) - x) < 8:
                out, joined = [], ""
                for u in nx.tokens[j:j + 3]:
                    joined += u.f
                    out.append(joined)
                return out
        return []

    @staticmethod
    def _same(token, word, ocr):
        if token == word:
            return True
        return ocr and len(word) >= 5 and R.distance(token, word, 1) <= 1

    def _value(self, rows, i, lab, below):
        """(row, start, end, had_colon) of the text that belongs to a label."""
        row = rows[i]
        if self.black:
            here = row.rect(lab[3], lab[4])
            if any(r.x1 > here.x1 and r.x0 < here.x1 + 160 and r.y0 < here.y1 and r.y1 > here.y0 for r in self.black):
                return None                        # the value is under the tape
        labs = self.labels(row)
        after = [l for l in labs if l[3] >= lab[4]]
        first = lab[4]
        while after and not lab[5] and row.text[first:after[0][3]].strip() in ("/", "-", "–", "&", "ve", "and"):
            first = after.pop(0)[4]                # "Doğum Tarihi / Yaş: ...": the value stands behind both
        nxt = after[0] if after else None
        end = nxt[3] if nxt else len(row.text)
        filler = (FILLER_OCR if row.ocr else FILLER).match(row.text[first:end]).group()
        start = first + len(filler)
        rest = row.text[start:end]
        good = len(re.findall(r"\w", rest)) >= 2
        number = lab[2] in (R.ID, R.BIRTH, R.PROTOCOL, R.RECORD, R.PHONE) and "YER" not in row.f[lab[3]:lab[4]]
        label = "".join(row.f[lab[3]:lab[4]].split())
        if not lab[5] and label in R.PARTS and self._repeated(row, label):
            good = False                           # cards side by side: the values stand below
        elif number:
            good = len(R.digits_of(rest)) >= 2     # these values contain digits, anything else is noise
        elif lab[2] in (R.PATIENT, R.NAME) and good and below and self._is_heading(rows, i, lab, rest, filler):
            good = False
        elif lab[2] in (R.PATIENT, R.NAME) and good:
            w = re.match(r"[^\W_]+", R.fold(rest))
            good = not (w and w.group() in R.NOT_NAME - R.TITLES - R.ROLES)
        if good:
            return row, start, end, lab[5] or first != lab[4] or bool(re.search("[:;=>]", filler))
        if not below or not row.flat:
            return None
        x0 = row.x_at(lab[3])
        x1 = row.x_at(nxt[3]) if nxt else None
        x0, x1 = (x0 or 0) - 6, (x1 - 3) if x1 else (row.x_at(lab[4] - 1, True) or 0) + 160
        skip = 1 + lab[6]
        for other in rows[i + skip:i + skip + 5]:
            if not other.flat or other.y - row.y > (3.4 + 1.6 * lab[6]) * max(row.h * (1.3 if row.ocr else 1), 12):
                break
            if len(re.findall(r"\w", other.text)) < 3:
                continue                           # a speck
            idx = [k for k, c in enumerate(other.cmap) if c and x0 <= (c[0] + c[2]) / 2 <= x1]
            if not idx:
                continue
            a, b = idx[0], idx[-1] + 1
            while a and other.cmap[a - 1]:         # started inside a word
                a -= 1
            if any(l[3] < b and l[4] > a for l in self.labels(other)):
                return None
            if lab[2] in (R.ADDRESS, R.PATIENT, R.NAME, R.RELATIVE):         # the whole cell, also under a centred heading
                left = max((l[4] for l in self.labels(other) if l[4] <= a), default=0)
                a = max(other.text.rfind(GAP, 0, a) + len(GAP) if GAP in other.text[:a] else 0, left)
                b = max(b, other.text.find(GAP, b)) if lab[2] == R.ADDRESS else b
            if number and len(R.digits_of(other.text[a:b])) < 2:
                continue                           # a stray mark, or the second line of the heading
            if not number and len(re.findall(r"[^\W\d_]", other.text[a:b])) < 3 and lab[2] in (R.PATIENT, R.NAME):
                continue
            return other, a, b, True
        return None

    def _is_heading(self, rows, i, lab, rest, filler):
        """"Adı Soyadı | Görevi": is the text to the right a heading too, with names in the lines below?"""
        row = rows[i]
        if ":" in row.text or not filler.startswith(GAP) or i + 1 >= len(rows) or \
                any(t.f in R.FIRST_NAMES or R.surname(t.f) for t in row.tokens if t.a >= lab[4]):
            return False
        x, nx = row.x_at(lab[3]), rows[i + 1]
        if not nx.flat or self.labels(nx) or nx.y - row.y > 4 * max(row.h, 10):
            return False
        cell = [t for t in nx.tokens if x - 25 < (nx.x_at(t.a) or 0) < x + 160]
        return len(cell) > 1 and all(t.cap and t.f.isalpha() and t.f not in R.NOT_NAME for t in cell[:2]) and \
            abs(nx.x_at(cell[0].a) - x) < 25 and GAP not in nx.text[cell[0].b:cell[1].a]

    def _name(self, row, a, b, colon, wide=False):
        """Reads a person's name from a value. Returns (start, end, tokens, titled) or None."""
        toks = [t for t in row.tokens if t.a >= a and t.b <= b]
        got, titled, last = [], False, None
        for t in toks:
            if last is not None and GAP in row.text[last:t.a]:
                break
            if not got and (t.f in R.TITLES | R.ROLES or re.match(r"\. ?(Dr|DR)\b", row.text[t.b:])):
                titled, last = True, t.b
                continue
            if not t.f.isalpha() or (t.f in R.NOT_NAME) or (not t.cap and not (colon and len(got) < 3)):
                break
            if got and re.search(r"[;:()/]|\. ", row.text[last:t.a]) and len(got[-1].f) > 2:
                break
            got.append(t)
            last = t.b
            rest = row.text[last:]
            if len(got) == 1 and wide and rest.startswith(GAP):        # first name and surname in separate boxes
                n = next((u for u in toks if u.a > last), None)
                if n and n.cap and n.f.isalpha() and len(n.f) > 1 and n.f not in R.NOT_NAME and \
                        (not row.text[n.b:].strip() or row.text[n.b:].startswith(GAP)):
                    got.append(n)
                break
            if len(got) == 5:
                break
        if not got or sum(len(t.f) for t in got) < 3:
            return None
        return got[0].a, got[-1].b, tuple(t.f for t in got), titled

    def _name_below(self, rows, i, lab, vrow, s, e, count):
        """The rest of a name that wraps inside a narrow table cell: (row, start, end, tokens) or None."""
        tail = vrow.text[e:]
        k = next((n for n, r in enumerate(rows) if r is vrow), None)
        if (tail.strip(" .") and not tail.lstrip(".").startswith(GAP)) or k is None or k + 1 >= len(rows) or not vrow.flat:
            return None
        nx, x, x_label = rows[k + 1], vrow.x_at(s), rows[i].x_at(lab[3])
        if not nx.flat or nx.y - vrow.y > (1.9 if count == 1 else 1.5) * max(vrow.h, 8):
            return None
        if vrow is rows[i] and any(c and x_label - 4 <= c[0] < x - 10 for c in nx.cmap):
            if count > 1 or GAP in vrow.text[lab[4]:s]:
                return None                        # the next line has a label of its own
            x = x_label                            # label and name share a cell, the line wraps to its left edge
        for j, t in enumerate(nx.tokens):
            if abs((nx.x_at(t.a) or 0) - x) < 8:
                got = []
                for u in nx.tokens[j:j + 3]:
                    if got and GAP in nx.text[got[-1].b:u.a]:
                        break
                    if got and not u.cap and count == 1:
                        break
                    if not u.f.isalpha() or not u.cap or u.f in R.NOT_NAME or len(u.f) < 2:
                        return None
                    got.append(u)
                after = nx.text[got[-1].b:]
                if after.strip() and not after.startswith(GAP):
                    if count > 1 or len(got) > 1:  # "Adı Soyadı: Berfin | Örnekçi tarafından imzalandı"
                        return None
                    nxt = next((u for u in nx.tokens if u.a > got[0].b), None)
                    if nxt is None or nxt.cap or not nxt.f.isalpha():
                        return None
                return nx, got[0].a, got[-1].b, tuple(u.f for u in got)
        return None

    def _heading_owner(self, rows, i, lab):
        """Whose name is it? Looks left of a general "Name" label, then at short headings above."""
        row = rows[i]
        before = [t.f for t in row.tokens if t.b <= lab[3]]
        for f in reversed(before[-3:]):
            if f in R.DOCTOR_WORDS:
                return "doctor"
            if f in R.PERSON_WORDS:
                return "person"
        for other in reversed(rows[max(0, i - 3):i]):
            if ":" in other.text or not 1 <= len(other.tokens) <= 5:
                continue
            fs = {t.f for t in other.tokens}
            if fs & R.PERSON_WORDS:
                return "person"
            if fs & R.DOCTOR_WORDS:
                return "doctor"
        return None

    # ------------------------------------------------------------ labels

    def _labelled(self, rows, i, below):
        row, out = rows[i], []
        protect = []
        for lab in self.labels(row):
            kind = lab[2]
            if kind == R.OTHER:
                continue
            count = len(out) + len(protect)
            out += self._field(rows, i, lab, below, protect)
            if len(out) + len(protect) == count and kind not in (R.STUDY, R.DOCTOR, R.ADDRESS) and row.ocr:
                self.empty.append((row.page, kind, row.rect(lab[3], lab[4])))
        for r, s, e in protect:
            r.__dict__.setdefault("_protect", []).append((s, e))
        return out

    def _field(self, rows, i, lab, below, protect):
        """Everything that belongs to one label."""
        row, kind, out = rows[i], lab[2], []
        got = self._value(rows, i, lab, below)
        if not got:
            return out
        if got[0] is not row and row.flat:
            for cell in self._column(rows, lab, got):
                out += self._take(rows, i, lab, cell, protect)
        return self._take(rows, i, lab, got, protect) + out

    def _column(self, rows, lab, got):
        """The cells below the first value of a table column: a screening or enrolment list."""
        kind, first = lab[2], got[0]
        if kind not in (R.PATIENT, R.NAME, R.RELATIVE, R.ID, R.BIRTH, R.RECORD, R.PHONE):
            return
        k = next(n for n, r in enumerate(rows) if r is first)
        x0 = first.x_at(got[1])
        last, misses = first, 0
        for other in rows[k + 1:]:
            if not other.flat or other.y - last.y > 4 * max(other.h, first.h, 10) or self.labels(other) or misses > 2:
                return
            cells = [c.strip() for c in other.text.split(GAP) if c.strip()]
            if len(cells) > len({*cells}) and cells[0] == cells[1]:
                return                             # the next heading of cards side by side: Title | Title | Title
            a = min((m.start() for m in CELL.finditer(other.text)), key=lambda n: abs((other.x_at(n) or 0) - x0), default=0)
            b = other.text.find(GAP, a)
            b = b if b > 0 else len(other.text)
            if abs((other.x_at(a) or 0) - x0) > 25:
                continue                           # nothing in this column, as in the second line of another cell
            cell = other.text[a:b]
            words = [t for t in other.tokens if t.a >= a and t.b <= b]
            if kind in (R.PATIENT, R.NAME, R.RELATIVE):
                good = 1 <= len(words) <= 4 and all(t.cap and t.f.isalpha() and t.f not in R.NOT_NAME for t in words) \
                    and (GAP in other.text or len(words) > 1 or other.y - last.y < 1.9 * max(last.h, 8)) and not re.search(r"[:;()]", cell)
            else:
                good = 4 <= len(R.digits_of(cell)) and len(cell) < 60
            if good:
                yield other, a, b, True
                last, misses = other, 0
            else:
                misses += 1

    def _take(self, rows, i, lab, got, protect):
        """Reads the value of a label. got: what _value returns."""
        row, kind, out = rows[i], lab[2], []
        vrow, a, b, colon = got
        part = "".join(row.f[lab[3]:lab[4]].split()) in R.PARTS

        if kind in (R.PATIENT, R.NAME, R.RELATIVE, R.DOCTOR):
            nm = self._name(vrow, a, b, colon, wide=not part and vrow is row)
            if not nm:
                last = [t for t in vrow.tokens if a <= t.a < b]
                more = kind == R.DOCTOR and last and all(t.f in R.TITLES for t in last) and \
                    self._name_below(rows, i, lab, vrow, last[0].a, last[-1].b, 1)
                if more:                           # "Doç. Dr." and the name in the next line
                    self.doctors.add(more[3])
                    out += self._hit(*more[:3], R.DOCTOR, False, "doctor")
                return out
            s, e, toks, titled = nm
            if "".join(row.f[lab[3]:lab[4]].split()) in ("HASTA", "HASTAMIZ", "PATIENT"):
                words = [t for t in vrow.tokens if s <= t.a < e]         # "Hasta: Onam verdi" is no name
                if not all(t.cap for t in words) or len(words) < 2 and toks[0] not in R.FIRST_NAMES:
                    return out
            if part and len(vrow.tokens) and {t.f for t in vrow.tokens if e <= t.a < e + 25} & R.PLACE_WORDS:
                return out                         # "Adı: Örnek Hastanesi"
            start = s
            if vrow.ocr and len(toks) > 1 and len(toks[0]) < 3 and toks[0] not in R.FIRST_NAMES and toks[1] in R.FIRST_NAMES:
                toks = toks[1:]                    # a speck that was read as letters
                start = next(t.a for t in vrow.tokens if t.a > s)
            more = self._name_below(rows, i, lab, vrow, start, e, len(toks))
            if more:
                toks += more[3]
            owner = "doctor" if kind == R.DOCTOR else "person"
            if kind == R.NAME:
                owner = self._heading_owner(rows, i, lab) or ("doctor" if titled else "person")
            if owner == "doctor" or toks in self.keep:
                if len(toks) > 1:
                    self.doctors.add(toks)
                if more:
                    out += self._hit(*more[:3], R.DOCTOR, False, "doctor")
                    more[0].__dict__.setdefault("_kept", []).append(more[1])
                out += self._hit(vrow, s, e, R.DOCTOR, False, "doctor")
                return out
            if len(toks) == 1 and vrow.ocr and not part:        # AYŞEŞAHİN: the blank was lost
                w = toks[0]
                cut = next((n for n in range(len(w) - 3, 2, -1) if w[:n] in R.FIRST_NAMES), 0)
                toks = (w[:cut], w[cut:]) if cut else toks
            if len(toks) == 1 and kind != R.RELATIVE and vrow.ocr and not part:
                self.empty.append((vrow.page, R.HALF, vrow.rect(s, e)))      # first name or surname not read
            if len(toks) > 1 or kind == R.PATIENT or part:
                self.people[toks] = Person(toks, titled)
            out += self._hit(vrow, s, e, R.PATIENT if kind != R.RELATIVE else R.RELATIVE)
            if more:
                out += self._hit(*more[:3], R.PATIENT if kind != R.RELATIVE else R.RELATIVE)

        elif kind == R.BIRTH:
            dates = list(R.DATE.finditer(vrow.f, a, b))
            if vrow is not row and len(dates) > 1:
                dates = dates[:1]                  # the next column of a table
            for m in dates:
                self.dates.add(self._date_key(m.group()))
                out += self._hit(vrow, m.start(), m.end(), R.BIRTH)
            label_text = row.f[lab[3]:lab[4]]
            if not dates and "".join(label_text.split()) in ("DT", "BORN"):
                return out                         # "DT: 180 ms" is a finding of the echo
            if "YER" in label_text or "PLACE" in label_text or not dates:
                s, e = self._chunk(vrow, a, b, spaces=True)
                if e > s and (dates or "YER" in label_text or "PLACE" in label_text or
                              len(R.digits_of(vrow.text[s:e])) >= 4):
                    out += self._hit(vrow, s, e, R.BIRTH)

        elif kind == R.ID:
            m = re.compile(r"[0-9OoQDIlıİSsBZzG|!][0-9OoQDIlıİSsBZzG|! .\-]*").match(vrow.text, a, b)
            if m:
                d = R.digits_of(m.group().translate(R.OCR_DIGITS))
                if len(d) >= 7:
                    self.numbers[d] = R.ID
                    out += self._hit(vrow, m.start(), m.end(), R.ID)
            m = None if out else MASKED.match(vrow.text, a, b)
            if m and len(R.digits_of(m.group())) > 1:                # XXX-XX-4821: the last digits still help to find somebody
                out += self._hit(vrow, m.start(), m.end(), R.ID)
            if not out and row.ocr:                # badly misread, but the length fits
                w = next((w for w in re.finditer(r"\S{9,14}", vrow.text[a:b]) if re.search(r"\d", w.group())), None)
                if w:
                    out += self._hit(vrow, a + w.start(), a + w.end(), R.ID)

        elif kind in (R.PROTOCOL, R.RECORD):
            s, e = self._chunk(vrow, a, b)
            whole = re.match(r"\W*(\d{1,3}(?: \d{3})+)(?!\S)", vrow.text[a:b])        # 12 345 678
            for m in [] if whole else list(re.finditer(r"\S+(?: ?/ ?\d+(?![.\d]))?", vrow.text[a:b].split(GAP)[0]))[:3]:
                if len(R.digits_of(m.group())) >= 3:         # skips stray marks before the number
                    s, e = a + m.start(), a + m.end()
                    break
            if vrow.text[s:e].endswith(")") and "(" not in vrow.text[s:e]:
                e -= 1                             # (MRN 904-82-1175)
            if whole:
                s, e = a + whole.start(1), a + whole.end(1)
            v = vrow.text[s:e].strip()
            if sum(c.isdigit() for c in v) < 2:
                return out
            plain = v.translate(R.OCR_DIGITS) if row.ocr else v      # 2383799B in a scan is a number
            if row.ocr and len(re.findall(r"[^\W_]", v)) < 5:
                return out                         # "115p" is a misread number, not a study code: the user has to look
            label = "".join(row.f[lab[3]:lab[4]].split())
            names = {label, label + "NO"}          # "Chart #" is "Chart No"
            own = names & R.OWN_NUMBER or names & R.FILE_NUMBER and not re.search(r"[^\W\d_]", plain)
            if not own and R.looks_like_study_code(plain if len(R.digits_of(plain)) >= 6 else v):
                out += self._hit(vrow, s, e, kind, False, "study code")
                protect.append((vrow, s, e))
                return out
            tape = kind == R.RECORD or self.o.protocol_no
            out += self._hit(vrow, s, e, kind, tape, "" if tape else "option off")
            if tape and len(R.digits_of(v)) >= 5:
                self.numbers[R.digits_of(v)] = kind
            if not tape:
                protect.append((vrow, s, e))

        elif kind == R.STUDY:
            s, e = self._chunk(vrow, a, b)
            protect.append((vrow, s, e))

        elif kind == R.ADDRESS:
            s, e = self._chunk(vrow, a, b, spaces=True)
            if e - s < 5:
                return out
            if not colon and vrow is row:          # "Hastanın adresi Moda Cad. No 5 İzmir olarak kaydedildi"
                e = places.end_of(vrow, s, e) or e
            owner = [t.f for t in row.tokens if t.b <= lab[3]][-1:]        # "Kurum Adresi", "Site Address"
            line = vrow.f[s:e]
            other_one = bool(owner) and owner[0] in places.OWNER and not row.text[:lab[3]].endswith(GAP) or \
                bool({t.f for t in vrow.tokens if s <= t.a < e} & places.INSTITUTION or places.COMPANY.search(line)) and \
                not places.NEARBY.search(line) and not re.search(r"\d", line)          # the first line names a company
            tape = self.o.addresses and not other_one
            why = "" if tape else "address of an institution" if other_one else "option off"

            def add(r, a, b):
                r.__dict__.setdefault("_place", []).append((a, b))
                return self._hit(r, a, b, R.ADDRESS, tape, why)

            out += add(vrow, s, e)
            left, prev = vrow.x_at(s), vrow
            k = rows.index(vrow)
            for other in rows[k + 1:k + 4]:    # following lines of the same address
                if not other.flat or other.y - prev.y > 1.7 * prev.h or self.labels(other):
                    break
                x = other.x_at(0) or 0
                under_label = abs(x - (vrow.x_at(0) or 0)) < 6 and len(other.tokens) < 8
                if left is None or (abs(x - left) > 12 and not under_label):
                    break
                s2, e2 = self._chunk(other, 0, len(other.text), spaces=True)
                out += add(other, s2, e2)
                prev = other

        elif kind == R.MAIL:
            s, e = self._chunk(vrow, a, b)
            if e - s >= 5 and re.search(r"[@.©]|\d", vrow.text[s:e]):
                out += self._hit(vrow, s, e, R.MAIL)

        elif kind == R.PHONE:
            m = re.compile(r"[+(]?\d[\d ()\-./]{5,}\d").match(vrow.text, a, b)
            if m and len(R.digits_of(m.group())) >= 7:
                out += self._hit(vrow, m.start(), m.end(), R.PHONE)

        return out

    @staticmethod
    def _chunk(row, a, b, spaces=False):
        """First piece of a value: up to a blank, or up to a column gap."""
        text = row.text[a:b]
        if spaces:
            cut = text.find(GAP)
            return a, a + len(text if cut < 0 else text[:cut])
        m = re.match(r"\S+(?: ?/ ?\d+(?![.\d]))?", text)
        return a, a + (m.end() if m else 0)

    @staticmethod
    def _date_key(s):
        s = R.fold(s)
        n = re.findall(r"\d+", s)
        mon = re.search(R.MONTHS, s)
        if mon and len(n) == 2:
            names = R.MONTHS.split("|")
            i = names.index(mon.group())
            n = [n[0], str((i if i < 12 else i - 12 if i < 24 else
                            {"JAN": 0, "FEB": 1, "MAR": 2, "APR": 3, "JUN": 5, "JUL": 6, "AUG": 7, "SEP": 8, "OCT": 9,
                             "NOV": 10, "DEC": 11}[mon.group()]) + 1), n[1]]
        if len(n) != 3:
            return s
        if len(n[0]) == 4:
            n.reverse()
        return f"{int(n[0])}.{int(n[1])}.{n[2][-2:]}"

    # ------------------------------------------------------------ every row

    def _row(self, row, before, around=()):
        out = []
        text, f = row.text, row.f
        prot = row.__dict__.get("_protect", [])

        def free(a, b):
            return not any(s < b and e > a for s, e in prot)

        for m in R.MAIL_RE.finditer(text):
            out += self._hit(row, m.start(), m.end(), R.MAIL)
        for m in R.IBAN_RE.finditer(f):
            if R.iban_ok(m.group()) or row.ocr:
                out += self._hit(row, m.start(), m.end(), R.IBAN)
        rest = text                                # numbers already explained are blanked out
        for m in R.ELEVEN_RE.finditer(text):
            if R.tckn_ok(m.group()):
                out += self._hit(row, m.start(), m.end(), R.ID)
            elif R.phone_ok(m.group()) or not free(m.start(), m.end()):
                continue
            else:
                out += self._hit(row, m.start(), m.end(), R.ID, row.ocr, "check digit wrong")
            rest = rest[:m.start()] + "#" * 11 + rest[m.end():]
        for m in R.DATE.finditer(f):
            rest = rest[:m.start()] + "#" * len(m.group()) + rest[m.end():]
        for m in R.DIGITS_RE.finditer(rest):
            raw = m.group()
            if re.fullmatch(r"[\d .\-]+", raw) and R.tckn_ok(R.digits_of(raw)):
                out += self._hit(row, m.start(), m.end(), R.ID)
            elif free(m.start(), m.end()) and R.phone_ok(raw):
                out += self._hit(row, m.start(), m.end(), R.PHONE)
        if row.ocr:
            for m in re.finditer(r"(?<![A-Za-z0-9])[0-9OoQDIlısSBZzG|]{11}(?![A-Za-z0-9])", text):
                if sum(c.isdigit() for c in m.group()) >= 8 and R.tckn_ok(m.group().translate(R.OCR_DIGITS)):
                    out += self._hit(row, m.start(), m.end(), R.ID)
        for m in R.DATE.finditer(f):
            if self.dates and self._date_key(m.group()) in self.dates:
                out += self._hit(row, m.start(), m.end(), R.BIRTH)
        for m in R.BORN.finditer(f):               # "1965 doğumlu", "born on 3 March 1965"
            s, e = m.span(1) if m.group(1) else m.span(2)
            out += self._hit(row, s, e, R.BIRTH)
        if self.numbers:
            for m in re.finditer(r"\d[\d/.\-]{3,}\d", text):
                d = R.digits_of(m.group())
                if d in self.numbers and free(m.start(), m.end()):
                    out += self._hit(row, m.start(), m.end(), self.numbers[d])
        out += self._names(row, before)
        personal = {R.ID, R.BIRTH, R.PATIENT, R.MAYBE}
        if row.ocr and re.match(r"\S{2,5} ?[:;.]\s*\d{6,10}\s*$", text) and free(0, len(text)) and \
                len({h.kind for r in around for h in self.found.get(id(r), []) if h.tape} & personal) >= 2:
            m = re.search(r"\d{6,10}", text)       # "MAN: 5946989" among name and birth date is a misread "MRN"
            tape = self.o.protocol_no
            out += self._hit(row, m.start(), m.end(), R.RECORD, tape, "" if tape else "option off")
        if row.ocr and len({h.kind for h in out + self.found.get(id(row), []) if h.tape} &
                           {R.ID, R.BIRTH, R.PATIENT, R.MAYBE}) >= 2:
            # an old date or a long number in a line full of personal data, whose label was not readable
            for m in re.finditer(r"(?<!\d)\d{1,2}[. /-]?\d{1,2}[. /-]?((?:19|20)\d\d)(?!\d)", text):
                if int(m.group(1)) < date.today().year - 1 and free(m.start(), m.end()):
                    out += self._hit(row, m.start(), m.end(), R.BIRTH)
            for m in re.finditer(r"(?<![\d.,/])\d{6,10}(?![\d.,/]?\d)", text):
                if free(m.start(), m.end()):
                    tape = self.o.protocol_no
                    out += self._hit(row, m.start(), m.end(), R.RECORD, tape, "" if tape else "option off")
        return out

    # ------------------------------------------------------------ names

    @staticmethod
    def _is(token, word, ocr, slack=True):
        """Is this token the given name, allowing for endings and OCR errors?"""
        if token == word:
            return True
        if len(word) >= 3 and token.startswith(word) and token[len(word):] in R.SUFFIXES:
            return True
        if not ocr or len(word) < 5:
            return False
        n = R.allowed_errors(word) if slack else (1 if len(word) >= 6 else 0)
        return n > 0 and R.distance(token, word, n) <= n

    def _end(self, row, i):
        """End of a name including its ending: Yılmaz'ın"""
        m = re.match(r"'[A-Z]{1,5}(?![A-Z])", row.f[row.tokens[i].b:])
        return row.tokens[i].b + (m.end() if m else 0)

    def _joined(self, row, i):
        """Do tokens i and i + 1 stand directly next to each other?"""
        t = row.tokens
        gap = row.text[t[i].b:t[i + 1].a]
        return GAP not in gap and len(gap) <= 3 and not re.search(r"[;:()\d\x00-\x1f]", gap)

    def _doctor_spans(self, row, before):
        """Names of doctors and staff: [(first token, last token + 1, how)]
        how: "title" (Dr. X), "role" (Hemşire X, or X, Hemşire) or "known" (named elsewhere)."""
        t, spans, i = row.tokens, [], 0
        carry = bool(before and before.tokens and before.tokens[-1].f in R.TITLES)

        def role(k):
            return t[k].cap and (t[k].f in R.ROLES or t[k].f == "HEM" and row.text[t[k].b:t[k].b + 1] == ".")

        while i < len(t):
            after = "title" if i == 0 and carry else ""
            j = i
            while j < len(t) and t[j].cap:
                if t[j].f in R.TITLES or re.match(r"\. ?(Dr|DR)\b", row.text[t[j].b:]):
                    after = "title"
                elif role(j):
                    after = "role"
                else:
                    break
                j += 1
            if after:
                k = j
                while k < len(t) and k - j < 4 and t[k].cap and t[k].f.isalpha() and t[k].f not in R.NOT_NAME:
                    if k > j and (not self._joined(row, k - 1) or
                                  ("," in row.text[t[k - 1].b:t[k].a])):
                        break
                    if k == j and j and GAP in row.text[t[j - 1].b:t[k].a]:
                        break
                    k += 1
                if k > j:
                    spans.append((j, k, after))
                i = max(k, i + 1)
            else:
                i += 1
        for r in range(len(t)):                    # "Nurten Deneme, Araştırma Hemşiresi", "John Smith, MD"
            if role(r) or t[r].f in R.LETTERS and row.text[t[r].a:t[r].b][:2].isupper() or \
                    r + 1 < len(t) and re.match(r"M\. ?D\b", row.text[t[r].a:]):
                while r and t[r - 1].cap and t[r - 1].f in R.ROLE_KIND:
                    r -= 1
                if r and re.fullmatch(r"\s*[,(/\-–]\s*", row.text[t[r - 1].b:t[r].a]):
                    s = self._name_before(row, r)
                    if s is not None:
                        spans.append((s, r, "role"))
        spans += self._signature(row)
        for a in row.__dict__.get("_kept", ()):    # second line of a doctor's name in a table cell
            spans += [(k, k + 1, "known") for k, tok in enumerate(t) if tok.a == a]
        for doc in self.doctors:
            n = len(doc)
            for i in range(len(t) - n + 1):
                if i and t[i - 1].f in ("HASTA", "HASTAMIZ", "PATIENT") and self._joined(row, i - 1):
                    continue                       # a patient with the same name
                if all(self._is(t[i + k].f, doc[k], row.ocr) for k in range(n)):
                    spans.append((i, i + n, "known"))
        return [s for s in spans if not self._in_place(row, s[0])]

    def _name_before(self, row, r):
        """First token of a name of two or three words that ends right before token r, or None."""
        t, s = row.tokens, r
        while s and r - s < 3 and t[s - 1].cap and t[s - 1].f.isalpha() and t[s - 1].f not in R.NOT_NAME \
                and (s == r or self._joined(row, s - 1) and "," not in row.text[t[s - 1].b:t[s].a]):
            s -= 1
        return s if r - s >= 2 else None

    def _signature(self, row):
        """A name alone in its cell with the role in the line below, as in a signature block."""
        nx, t, out = row.__dict__.get("_next"), row.tokens, []
        if nx is None or not (row.flat and nx.flat) or not 0 < nx.y - row.y < 2.4 * max(row.h, 8):
            return out
        for r, tok in enumerate(nx.tokens):
            first = r
            while first and nx.tokens[first - 1].f in R.ROLE_KIND:
                first -= 1
            left = nx.text[:nx.tokens[first].a]
            right = nx.text[tok.b:]
            if tok.f not in R.ROLES or not tok.cap or left.strip() and not left.endswith(GAP) \
                    or right.strip() and not right.startswith(GAP):
                continue
            x0, x1 = nx.x_at(nx.tokens[first].a), nx.x_at(tok.b - 1, True)
            for e in range(2, len(t) + 1):
                s = self._name_before(row, e)
                if s is None:
                    continue
                before, after = row.text[:t[s].a], row.text[t[e - 1].b:]
                if before.strip() and not before.endswith(GAP) or after.strip() and not after.startswith(GAP):
                    continue
                a0, a1 = row.x_at(t[s].a), row.x_at(t[e - 1].b - 1, True)
                if abs(a0 - x0) < 10 or abs((a0 + a1) - (x0 + x1)) < 24:
                    out.append((s, e, "role"))
        return out

    def _staff_only(self, f):
        """A name of a doctor or staff member that no patient or relative has."""
        return any(f in d for d in self.doctors) and not any(f in p.tokens for p in self.people.values())

    def _names(self, row, before):
        t, text, out = row.tokens, row.text, []
        if not t:
            return out
        docs = self._doctor_spans(row, before)
        used = {i for i in range(len(t)) if self._in_place(row, i)}
        in_label = {k for l in self.labels(row) for k in range(l[0], l[1])}

        # 1. words the user wants taped
        for words in self.extra:
            n = len(words)
            for i in range(len(t) - n + 1):
                if all(self._is(t[i + k].f, words[k], row.ocr) for k in range(n)):
                    out += self._hit(row, t[i].a, self._end(row, i + n - 1), R.WORD)
                    used.update(range(i, i + n))

        # 2. known people: two or more of their names together
        for p in self.people.values():
            i = 0
            while i < len(t):
                left, j = list(p.tokens), i
                while j < len(t) and not self._in_place(row, j) and (j == i or self._joined(row, j - 1)):
                    w = next((x for x in left if self._is(t[j].f, x, row.ocr)), None)
                    if w is None:
                        break
                    left.remove(w)
                    j += 1
                if j - i >= 2:
                    # only a doctor's title right before it protects the name of a known patient
                    keep = any(s == i and how == "title" for s, e, how in docs) and not p.titled
                    out += self._hit(row, t[i].a, self._end(row, j - 1), R.PATIENT, not keep,
                                     "same name as a doctor" if keep else "")
                    if not keep:
                        used.update(range(i, j))
                    i = j
                else:
                    i += 1

        # 3. doctors stay visible, but are shown
        kept = set()
        for s, e, _ in docs:
            e = next((k for k in range(s, e) if k in used), e)
            if e > s:
                out += self._hit(row, t[s].a, t[e - 1].b, R.DOCTOR, False, "doctor")
                kept.update(range(s, e))

        # 4. first name from the list followed by a capitalised word
        def more(j):
            """Does token j go on with the name before it?"""
            gap = row.text[t[j - 1].b:t[j].a]
            return j not in used and j not in kept and j not in in_label and (t[j].cap or gap == "-") and t[j].f.isalpha() and \
                t[j].f not in R.NOT_NAME and self._joined(row, j - 1) and "," not in gap and \
                ("." not in gap or len(t[j - 1].f) == 1 or t[j - 1].f in MOHAMMAD) and ("/" not in gap or tok.f in OWN_FIRST)

        def end_of_name(i):
            j = i + 1
            while j < len(t) and j - i < 5:
                k = j                              # "de la Cruz", "F. Kennedy", "O'Brien"
                while k < len(t) and k - j < 2 and t[k].f.isalpha() and (
                        t[k].f in R.PARTICLES and not t[k].cap and row.text[t[k].a - 1] in " -" or len(t[k].f) == 1 and t[k].cap):
                    k += 1
                if k > j and t[j].f in ("DA", "DE") and (tok.f in OWN_FIRST or k == len(t) or t[k].f not in R.FAMILY_NAMES):
                    break                          # "Ayşe de Ankara'da": Turkish for "too"
                if k < len(t) and tok.f not in OWN_FIRST and len(t[k].f) < 4 and row.text[t[k].a:t[k].b].isupper() and \
                        not row.text[tok.a:tok.b].isupper() and (len(t[k].f) < 3 or t[k].f not in SURNAMES) and \
                        not (k + 1 < len(t) and more(k + 1) and len(t[k + 1].f) > 1 and
                             t[k + 1].f in SURNAMES):
                    break                          # "Jones DJ" in a list of literature, but not "Alice KY Wong"
                if k < len(t) and more(k) and len(t[k].f) > 1 and all(self._joined(row, n - 1) for n in range(j, k)):
                    j = k + 1
                else:
                    break
            return j

        def known(i, j):
            """Is this a name? Returns its end, or 0. A first name is enough if it is nothing else. A word that can also
            be a name, or an initial, needs a well-known family name right behind it."""
            f, next_one = t[i].f, next((x.f for x in t[i + 1:j] if x.cap and len(x.f) > 1), "")
            if 1 < len(f) < 4 and f not in OWN_FIRST and text[t[i].a:t[i].b].isupper() and not row_upper and \
                    not (len(next_one) > 3 and text[t[i + 1].a:t[i + 1].b].isupper()):
                return 0                           # SAE, IRB, HLA
            if f in R.FIRST_NAMES:
                return j
            if (f in WORLD_FIRST_TOO or len(f) == 1 and text[t[i].b:t[i].b + 1] in (".", "'", "’")) and \
                    (next_one in R.FAMILY_NAMES or R.surname(next_one)):
                return j
            if f in MOHAMMAD and (next_one in R.FIRST_NAMES or next_one in WORLD_LAST):
                return j                           # Mohammad, as it is written in Bangladesh and Malaysia
            if historic(i, j):
                return j
            if (f in SURNAMES or R.surname(f)) and next_one in R.FIRST_NAMES and text[t[i].b:t[i + 1].a] == " ":
                return min(j, i + 3)               # Tanaka Hiroshi, ÖZTÜRK MEHMET
            return next((k for k in range(min(j, i + 4), i + 1, -1) if asian(i, k)), 0)

        def historic(i, j):
            """Mimar Sinan, Nene Hatun, Sokollu Mehmed Paşa"""
            f, rest = t[i].f, [x.f for x in t[i + 1:j]]
            if text[t[i].b:t[i + 1].a] != " ":
                return False
            return (f in TITLE_BEFORE or f in OLD_TURKISH) and rest[0] in OWN_FIRST | OLD_TURKISH or \
                rest[0] in ("PASA", "EFENDI", "HATUN", "REIS", "CELEBI") and len(f) > 3 or \
                rest[-1] in TITLE_BEHIND and (f in WORLD_FIRST_TOO or len(rest) > 1 and rest[0] in OWN_FIRST | OLD_TURKISH and
                                              f.endswith(("LU", "LI", "ZADE", "OGLU")))

        def asian(i, j):
            """Chen Wei, Kim Min-jun, Nguyen Van An, Haoran Li. Many of these are also everyday words."""
            w = [x.f for x in t[i:j]]
            capitals = sum(len(x.f) > 1 and text[x.a:x.b].isupper() for x in t[i:j])
            if capitals and max(map(len, w)) < 4 and not row_upper:
                return False
            for family, rest, a in ((w[0], w[1:], i + 1), (w[-1], w[:-1], i)):
                if family in FAMILY_FIRST and all(asian_given(f) for f in rest):
                    two = len(rest) == 2 and text[t[a].b:t[a + 1].a] == "-"         # Min-jun
                    plain = [f for f in rest if f not in SYLLABLE_WORDS or two]
                    if plain and (family not in SYLLABLE_WORDS or max(map(len, plain)) > 2 or len(plain) > 1) or \
                            family not in SYLLABLE_WORDS and len(family) > 3:
                        return True
            return False

        def likely(i, j):
            """A first name that is on no list, in front of a family name from another country."""
            f = t[i + 1].f
            return j if len(t[i].f) > 2 and text[t[i].b:t[i + 1].a] == " " and \
                (f in WORLD_LAST and f not in R.FIRST_NAMES and f not in WORLD_FIRST_TOO or R.foreign_surname(f)) else 0

        row_upper = text.isupper()
        for test in (known, likely):
            for i, tok in enumerate(t):
                if i in used or i in kept or i in in_label or not tok.cap or not tok.f.isalpha() or tok.f in R.NOT_NAME:
                    continue
                j = end_of_name(i)
                thing = next((k for k in range(i + 1, j) if t[k].f in R.THINGS), 0)
                if thing:                          # "Royal Marsden Risk Score": a name only up to there, if at all
                    j = thing if any(x.f in R.FAMILY_NAMES or R.surname(x.f) for x in t[i + 1:thing]) else i + 1
                polite = tok.f in R.CALLED_NAMES and j < len(t) and t[j].f in ("HANIM", "BEY") and self._joined(row, j - 1)
                sultan = i and re.fullmatch("I{1,3}|I?VI{0,3}", text[t[i - 1].a:t[i - 1].b]) and tok.f in OWN_FIRST | OLD_TURKISH
                if not polite and tok.f not in ONE_WORD and not sultan:              # II. Mahmud
                    j = test(i, j) if j - i > 1 else 0
                    if not j:
                        continue
                if j - i == 1 and self._staff_only(tok.f):         # "Nurten Hanım", named as a nurse elsewhere
                    out += self._hit(row, tok.a, tok.b, R.DOCTOR, False, "doctor")
                    kept.add(i)
                    continue
                place = self._place_after(row, i + 1, j + 3)
                tape = self.o.unlabelled_names and not place
                out += self._hit(row, t[i].a, self._end(row, j - 1), R.MAYBE, tape,
                                 "place name?" if place else "" if tape else "option off")
                if tape:
                    used.update(range(i, j))

        # a surname from the list or with a typical ending: before it stands a name, or behind it: "KAYA, Berfin"
        def free(k):
            return 0 <= k < len(t) and k not in used and k not in kept and k not in in_label and t[k].cap and \
                t[k].f.isalpha() and len(t[k].f) > 1 and t[k].f not in R.NOT_NAME

        for i in range(len(t)):
            a = b = i
            if not free(i):
                continue
            if R.surname(t[i].f):
                while i - a < 2 and free(a - 1) and re.fullmatch(" ", row.text[t[a - 1].b:t[a].a]):
                    a -= 1
            comma = i + 1 < len(t) and re.fullmatch(", ?", row.text[t[i].b:t[i + 1].a])
            if a == i and comma and free(i + 1) and t[i + 1].f in R.FIRST_NAMES and \
                    (R.surname(t[i].f) or t[i].f in WORLD_LAST or row.text[t[i].a:t[i].b].isupper() and len(t[i].f) > 2):
                b = i + 1
            if a == b or self._place_after(row, a, b + 3):
                continue
            tape = self.o.unlabelled_names
            out += self._hit(row, t[a].a, self._end(row, b), R.MAYBE, tape, "" if tape else "option off")
            if tape:
                used.update(range(a, b + 1))

        # "eşi Berfin": a relative
        for i in range(1, len(t)):
            two = free(i + 1) and self._joined(row, i)
            if t[i - 1].f in R.KIN and free(i) and (two or t[i].f in R.FIRST_NAMES) and self._joined(row, i - 1):
                tape = self.o.unlabelled_names
                out += self._hit(row, t[i].a, self._end(row, i + two), R.MAYBE, tape, "" if tape else "option off")
                if tape:
                    used.update(range(i, i + 1 + two))

        # after "Sayın" or "Mr." there is always a name
        for i in range(1, len(t)):
            p = t[i - 1]
            if (p.f in R.CALLED and p.cap and t[i].cap and i not in used and i not in kept and i not in in_label
                    and t[i].f.isalpha() and len(t[i].f) > 2 and t[i].f not in R.NOT_NAME
                    and (p.f != "MS" or row.text[p.a:p.b + 1] == "Ms.") and re.fullmatch(r"\.?\s*", row.text[p.b:t[i].a]) and self._joined(row, i - 1)):
                j = i + 1
                while j < len(t) and j - i < 3 and j not in used and j not in kept and t[j].cap and t[j].f.isalpha() \
                        and t[j].f not in R.NOT_NAME and self._joined(row, j - 1) and row.text[t[j - 1].b] == " ":
                    j += 1
                if j - i == 1 and self._staff_only(t[i].f):
                    out += self._hit(row, t[i].a, t[i].b, R.DOCTOR, False, "doctor")
                    kept.add(i)
                    continue
                tape = self.o.unlabelled_names
                out += self._hit(row, t[i].a, self._end(row, j - 1), R.MAYBE, tape, "" if tape else "option off")
                if tape:
                    used.update(range(i, j))

        # 5. one name of a known person on its own
        for i, tok in enumerate(t):
            if i in used or not tok.cap or len(tok.f) < 3 or not tok.f.isalpha():
                continue
            if tok.f in R.LABEL_FIRST and tok.f not in R.FIRST_NAMES:
                continue
            for p in self.people.values():
                if any(len(w) >= 3 and self._is(tok.f, w, row.ocr, slack=False) for w in p.tokens):
                    keep = i in kept or self._place_after(row, i + 1, i + 4)
                    if i not in kept:
                        out += self._hit(row, tok.a, self._end(row, i), R.PATIENT, not keep,
                                         "part of a place name" if keep else "")
                        used.add(i)
                    break
        return out

    # ------------------------------------------------------------ merge

    @staticmethod
    def _merge(hits):
        """Drops hits that lie inside another one. Tape wins over keep, long wins over short."""
        by_row = {}
        for h in hits:
            by_row.setdefault(id(h.row), []).append(h)
        out = []
        for group in by_row.values():
            group.sort(key=lambda h: (not h.tape, -(h.b - h.a)))
            kept = []
            for h in group:
                if any(k.a <= h.a and k.b >= h.b for k in kept):
                    continue
                if not h.tape and any(k.a < h.b and k.b > h.a for k in kept):
                    continue
                kept.append(h)
            out += kept
        out.sort(key=lambda h: (h.page, h.rects[0].y0, h.rects[0].x0))
        return out
