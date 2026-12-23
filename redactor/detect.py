"""Finds personal data in the rows of a document. Works on text only, never on the PDF itself."""
import re
from dataclasses import dataclass, field
from datetime import date

from . import rules as R
from .pages import GAP


MARK = re.compile(r"\s*(?:\([^)]*\))?\s*(?:[a-zıo]\s*)?[:;=|>]")
# what may stand between a label and its value; scans add stray marks and single letters
FILLER = re.compile(r"\s*(?:\([^)]*\))?[\s:;.=|\-–_]*")
FILLER_OCR = re.compile(r"(?:\s|\([^)]{0,30}\)|[^\w\s+(]|\((?!\d)|\b[a-zı](?=[\s:;|>(]|$))*")


@dataclass
class Options:
    protocol_no: bool = True        # tape hospital "Protokol No" (study codes always stay)
    unlabelled_names: bool = True   # tape "First Last" without a label, using the first-name list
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
                row._next = rows[i + 1] if i + 1 < len(rows) else None
            for i, row in enumerate(rows):
                labelled += self._labelled(rows, i, below)
        hits = labelled
        for rows in rows_by_page:                  # staff named with a title or role stay visible everywhere
            for i, row in enumerate(rows):
                for s, e, how in self._doctor_spans(row, rows[i - 1] if i else None):
                    name = tuple(t.f for t in row.tokens[s:e])
                    if how != "known" and 2 <= len(name) <= 3:
                        self.doctors.add(name)
        self.found = {}
        for h in labelled:
            self.found.setdefault(id(h.row), []).append(h)
        for rows in rows_by_page:
            for i, row in enumerate(rows):
                hits += self._row(row, rows[i - 1] if i else None)
        return self._merge(hits)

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
                if found:
                    kind, words, exact = found
                    alone = words == 1 and not marked and (len(t) > 4 or after.strip() and not after.startswith(GAP))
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
        nxt = next((l for l in labs if l[3] >= lab[4]), None)
        end = nxt[3] if nxt else len(row.text)
        filler = (FILLER_OCR if row.ocr else FILLER).match(row.text[lab[4]:end]).group()
        start = lab[4] + len(filler)
        rest = row.text[start:end]
        good = len(re.findall(r"\w", rest)) >= 2
        number = lab[2] in (R.ID, R.BIRTH, R.PROTOCOL, R.RECORD, R.PHONE) and "YER" not in row.f[lab[3]:lab[4]]
        if number:
            good = len(R.digits_of(rest)) >= 2     # these values contain digits, anything else is noise
        elif lab[2] in (R.PATIENT, R.NAME) and good:
            w = re.match(r"[^\W_]+", R.fold(rest))
            good = not (w and w.group() in R.NOT_NAME - R.TITLES - R.ROLES)
        if good:
            return row, start, end, lab[5] or bool(re.search("[:;=>]", filler))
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
            if number and len(R.digits_of(other.text[a:b])) < 2:
                continue                           # a stray mark, or the second line of the heading
            if not number and len(re.findall(r"[^\W\d_]", other.text[a:b])) < 3 and lab[2] in (R.PATIENT, R.NAME):
                continue
            return other, a, b, True
        return None

    def _name(self, row, a, b, colon):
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
                    if not u.f.isalpha() or not u.cap or u.f in R.NOT_NAME or len(u.f) < 2:
                        return None
                    got.append(u)
                after = nx.text[got[-1].b:]
                if after.strip() and not after.startswith(GAP):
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
        vrow, a, b, colon = got

        if kind in (R.PATIENT, R.NAME, R.RELATIVE, R.DOCTOR):
            nm = self._name(vrow, a, b, colon)
            if not nm:
                last = [t for t in vrow.tokens if a <= t.a < b]
                more = kind == R.DOCTOR and last and all(t.f in R.TITLES for t in last) and \
                    self._name_below(rows, i, lab, vrow, last[0].a, last[-1].b, 1)
                if more:                           # "Doç. Dr." and the name in the next line
                    self.doctors.add(more[3])
                    out += self._hit(*more[:3], R.DOCTOR, False, "doctor")
                return out
            s, e, toks, titled = nm
            more = self._name_below(rows, i, lab, vrow, s, e, len(toks))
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
            if len(toks) == 1 and vrow.ocr:        # AYŞEŞAHİN: the blank was lost
                w = toks[0]
                cut = next((n for n in range(len(w) - 3, 2, -1) if w[:n] in R.FIRST_NAMES), 0)
                toks = (w[:cut], w[cut:]) if cut else toks
            if len(toks) == 1 and kind != R.RELATIVE and vrow.ocr:
                self.empty.append((vrow.page, R.HALF, vrow.rect(s, e)))      # first name or surname not read
            if len(toks) > 1 or kind == R.PATIENT:
                self.people[toks] = Person(toks, titled)
            out += self._hit(vrow, s, e, R.PATIENT if kind != R.RELATIVE else R.RELATIVE)
            if more:
                out += self._hit(*more[:3], R.PATIENT if kind != R.RELATIVE else R.RELATIVE)

        elif kind == R.BIRTH:
            dates = list(R.DATE.finditer(vrow.f, a, b))
            for m in dates:
                self.dates.add(self._date_key(m.group()))
                out += self._hit(vrow, m.start(), m.end(), R.BIRTH)
            label_text = row.f[lab[3]:lab[4]]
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
            if not out and row.ocr:                # badly misread, but the length fits
                w = next((w for w in re.finditer(r"\S{9,14}", vrow.text[a:b]) if re.search(r"\d", w.group())), None)
                if w:
                    out += self._hit(vrow, a + w.start(), a + w.end(), R.ID)

        elif kind in (R.PROTOCOL, R.RECORD):
            s, e = self._chunk(vrow, a, b)
            for m in list(re.finditer(r"\S+(?: ?/ ?\d+)?", vrow.text[a:b].split(GAP)[0]))[:3]:
                if len(R.digits_of(m.group())) >= 3:         # skips stray marks before the number
                    s, e = a + m.start(), a + m.end()
                    break
            v = vrow.text[s:e].strip()
            if sum(c.isdigit() for c in v) < 2:
                return out
            plain = v.translate(R.OCR_DIGITS) if row.ocr else v      # 2383799B in a scan is a number
            if R.looks_like_study_code(plain if len(R.digits_of(plain)) >= 6 else v):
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
            out += self._hit(vrow, s, e, R.ADDRESS)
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
                out += self._hit(other, s2, e2, R.ADDRESS)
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
        m = re.match(r"\S+(?: ?/ ?\d+)?", text)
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

    def _row(self, row, before):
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
            if re.fullmatch(r"[\d ]+", raw) and R.tckn_ok(R.digits_of(raw)):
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
        if self.numbers:
            for m in re.finditer(r"\d[\d/.\-]{3,}\d", text):
                d = R.digits_of(m.group())
                if d in self.numbers and free(m.start(), m.end()):
                    out += self._hit(row, m.start(), m.end(), self.numbers[d])
        out += self._names(row, before)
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
        return GAP not in gap and len(gap) <= 3 and not re.search(r"[;:()\d]", gap)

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
        for r in range(len(t)):                    # "Nurten Deneme, Araştırma Hemşiresi"
            if role(r):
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
                if all(self._is(t[i + k].f, doc[k], row.ocr) for k in range(n)):
                    spans.append((i, i + n, "known"))
        return spans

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
        t, out = row.tokens, []
        if not t:
            return out
        docs = self._doctor_spans(row, before)
        used = set()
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
                while j < len(t) and (j == i or self._joined(row, j - 1)):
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
        for i, tok in enumerate(t):
            if i in used or i in kept or i in in_label or not tok.cap or tok.f not in R.FIRST_NAMES:
                continue
            j = i + 1
            while (j < len(t) and j - i < 4 and j not in used and j not in kept and j not in in_label and t[j].cap and t[j].f.isalpha()
                   and len(t[j].f) > 1 and t[j].f not in R.NOT_NAME and self._joined(row, j - 1)
                   and "," not in row.text[t[j - 1].b:t[j].a] and "." not in row.text[t[j - 1].b:t[j].a]):
                j += 1
            polite = j < len(t) and t[j].f in ("HANIM", "BEY") and self._joined(row, j - 1)
            if j - i < 2 and not polite:
                continue
            if j - i == 1 and self._staff_only(tok.f):         # "Nurten Hanım", named as a nurse elsewhere
                out += self._hit(row, tok.a, tok.b, R.DOCTOR, False, "doctor")
                kept.add(i)
                continue
            place = {x.f for x in t[i + 1:j + 3]} & R.PLACE_WORDS
            tape = self.o.unlabelled_names and not place
            out += self._hit(row, t[i].a, self._end(row, j - 1), R.MAYBE, tape,
                             "place name?" if place else "" if tape else "option off")
            if tape:
                used.update(range(i, j))

        # after "Sayın" or "Mr." there is always a name
        for i in range(1, len(t)):
            p = t[i - 1]
            if (p.f in R.CALLED and p.cap and t[i].cap and i not in used and i not in kept and i not in in_label
                    and t[i].f.isalpha() and len(t[i].f) > 2 and t[i].f not in R.NOT_NAME
                    and (p.f != "MS" or row.text[p.b:p.b + 1] == ".") and self._joined(row, i - 1)):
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
                    near = {x.f for x in t[i + 1:i + 4]}
                    keep = i in kept or bool(near & R.PLACE_WORDS)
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
