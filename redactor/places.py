"""Finds addresses by the words in them: Mah., Cad., Sok., No, Daire, Street, Apartment, a postal code, a city.

One such word is not enough. A street on its own ("Bağdat Caddesi") is only shown, and never taken for a person.
"""
import re
from dataclasses import dataclass

from . import flow, rules as R
from .pages import GAP, Token

MONTHS = set(R.MONTHS.split("|"))

# parts of an address
STREET, HOUSE, UNIT, POST, CITY = "street", "house", "unit", "post", "city"

TURKISH_STREET = {"MAHALLESI", "MAHALLE", "MAH", "MH", "CADDESI", "CADDE", "CAD", "CD", "SOKAGI", "SOKAK", "SOK", "SK",
                  "BULVARI", "BULVAR", "BULV", "BLV"}
SHORT = {"MH", "CAD", "CD", "SOK", "SK", "BLV"}   # also a disease, a cell marker or a shock: only with a full stop
ENDS = {"MAHALLESI", "CADDESI", "SOKAGI", "BULVARI"}                   # also in small letters: "Moda caddesi"
QUARTER = {"MAHALLESI", "MAHALLE", "MAH", "MH"}
WORLD_STREET = {"STREET", "AVENUE", "ROAD", "BOULEVARD"}
NUMBERED = {"ST", "AVE", "RD", "BLVD", "LANE", "LN", "DRIVE", "DR", "COURT", "CT", "PLACE", "PL", "WAY", "CLOSE", "TERRACE", "CRESCENT",
            "HIGHWAY", "HWY", "PARKWAY", "SQUARE", "SQ"}             # only behind a house number: "12 Oak Lane"
GERMAN_STREET = re.compile(r"[A-Z]{3,}(?:STRASSE|STRASE|STR|WEG|PLATZ|ALLEE|GASSE)|STRASSE|STRASE|STR")
BUILDING = {"SITESI", "APARTMANI", "APARTMAN", "APT", "PLAZA", "PLAZASI", "MEYDANI", "YOLU", "KOYU", "ISHANI", "HANI", "ISMERKEZI", "EVLERI",
            "KONUTLARI", "SITELERI", "LOJMANLARI", "PASAJI", "YERLESKESI", "KAMPUSU", "REZIDANS", "TOWER"}
ENDING = re.compile(r"(MAHALLESI|CADDESI|SOKAGI|BULVARI|APARTMANI|SITESI)(?:N|ND|NIN|NE|NA|NDE|NDA|NDEN|NDAN|NDEKI|NDAKI)")
FLAT = {"KAT", "DAIRE", "DAI", "FLOOR", "SUITE", "APARTMENT", "APT", "UNIT", "ROOM", "FLAT", "KAPI", "BLOCK"}
PROVINCES = set("""
ADANA ADIYAMAN AFYON AFYONKARAHISAR AGRI AKSARAY AMASYA ANKARA ANTALYA ARDAHAN ARTVIN AYDIN BALIKESIR BARTIN BATMAN BAYBURT BILECIK
BINGOL BITLIS BOLU BURDUR BURSA CANAKKALE CANKIRI CORUM DENIZLI DIYARBAKIR DUZCE EDIRNE ELAZIG ERZINCAN ERZURUM ESKISEHIR GAZIANTEP
GIRESUN GUMUSHANE HAKKARI HATAY IGDIR ISPARTA ISTANBUL IZMIR KAHRAMANMARAS KARABUK KARAMAN KARS KASTAMONU KAYSERI KILIS KIRIKKALE
KIRKLARELI KIRSEHIR KOCAELI KONYA KUTAHYA MALATYA MANISA MARDIN MERSIN MUGLA MUS NEVSEHIR NIGDE ORDU OSMANIYE RIZE SAKARYA SAMSUN
SANLIURFA SIIRT SINOP SIVAS SIRNAK TEKIRDAG TOKAT TRABZON TUNCELI USAK VAN YALOVA YOZGAT ZONGULDAK LEFKOSA
""".split())
WORDS_TOO = {"AGRI", "MUS", "VAN", "ORDU", "BATMAN", "KARAMAN", "AYDIN", "TOKAT", "KARS", "USAK", "BOLU", "RIZE"}      # need a stroke
CITIES = set("""
LONDON BERLIN PARIS HAMBURG WIEN VIENNA MUNCHEN MUNICH ZURICH AMSTERDAM BRUSSELS MADRID ROMA ROME MILANO BOSTON CHICAGO DUBLIN MANCHESTER
DRESDEN KOLN FRANKFURT BEIJING SHANGHAI GUANGZHOU SHENZHEN TOKYO OSAKA KYOTO SEOUL BUSAN HANOI BANGKOK JAKARTA MANILA SINGAPORE DELHI MUMBAI
KARACHI LAHORE DHAKA TEHRAN BAGHDAD DAMASCUS BEIRUT AMMAN CAIRO RIYADH DOHA DUBAI KUWAIT BAKU TBILISI YEREVAN TASHKENT ALMATY ASTANA MOSCOW
KYIV KIEV ATHENS SOFIA BUCHAREST BUDAPEST PRAGUE WARSAW STOCKHOLM COPENHAGEN OSLO HELSINKI LISBON BARCELONA GENEVA ROTTERDAM TORONTO
MONTREAL SYDNEY MELBOURNE HOUSTON PHILADELPHIA SEATTLE GAZIMAGUSA GIRNE
""".split())
COUNTRIES = set("""
TURKIYE TURKEY GERMANY DEUTSCHLAND ALMANYA KINGDOM UK ENGLAND INGILTERE USA STATES ABD FRANCE FRANSA AUSTRIA AVUSTURYA SWITZERLAND ISVICRE
BELGIUM BELCIKA NETHERLANDS HOLLANDA ITALY ITALYA SPAIN ISPANYA PORTUGAL GREECE YUNANISTAN BULGARIA BULGARISTAN ROMANIA ROMANYA HUNGARY
POLAND POLONYA SWEDEN ISVEC NORWAY DENMARK FINLAND IRELAND CANADA KANADA AUSTRALIA CHINA CIN JAPAN JAPONYA KOREA KORE VIETNAM THAILAND
INDONESIA MALAYSIA PHILIPPINES INDIA HINDISTAN PAKISTAN BANGLADESH NEPAL IRAN IRAQ IRAK SYRIA SURIYE LEBANON LUBNAN JORDAN EGYPT MISIR
ARABIA AZERBAIJAN AZERBAYCAN GEORGIA GURCISTAN ARMENIA RUSSIA RUSYA UKRAINE UKRAYNA KAZAKHSTAN KAZAKISTAN UZBEKISTAN KKTC CYPRUS KIBRIS
""".split())
STATES = set("AL AK AZ AR CA CO CT DE FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA RI SC SD "
             "TN TX UT VT VA WA WV WI WY DC".split())
UK_POST = re.compile(r"[A-Z]{1,2}\d[A-Z\d]? ?\d[A-Z]{2}")

# whose address is it? Written before it, or in the lines above
INSTITUTION = {"HASTANESI", "HASTANE", "UNIVERSITESI", "FAKULTESI", "KLINIGI", "MERKEZI", "VAKFI", "ECZANESI", "LABORATUVARI", "MUDURLUGU",
               "BAKANLIGI", "KURUMU", "KURULU", "DERNEGI", "POLIKLINIGI", "HOSPITAL", "UNIVERSITY", "CLINIC", "CENTER", "CENTRE", "INSTITUTE",
               "LTD", "STI", "INC", "GMBH", "LLC", "CORP", "CORPORATION", "ILAC", "PHARMA", "PHARMACEUTICALS", "COMMITTEE", "AGENCY", "KLINIKUM"}
OWNER = INSTITUTION | {"KURUM", "MERKEZ", "SITE", "FIRMA", "SIRKET", "SPONSOR", "DESTEKLEYICI", "COMPANY", "OFFICE", "WEB", "INTERNET", "IP", "IS",
                       "ECZANE", "KLINIK", "LABORATUVAR", "KURULUS", "HASTANENIN", "KURUMUN", "MERKEZIN"}
HOME = {"IKAMET", "IKAMETGAH", "OTURUYOR", "OTURAN", "OTURMAKTA", "YASIYOR", "YASAYAN", "EV", "EVI", "EVDE", "HOME", "LIVES", "LIVING", "RESIDES",
        "RESIDING", "RESIDENT"}
COMPANY = re.compile(r"\bA\. ?S\.")
NEARBY = re.compile(r"\b(?:KARSISI|ARKASI|YANI|ONU|CIVARI|LOJMAN|BEHIND|OPPOSITE|NEAR|NEXT TO)")        # "opposite the hospital"
SMALL = {"DE", "LA", "DU", "DES", "DER", "VAN", "VON", "DEL", "OF", "THE", "AM", "AN"}
LINKS = {"ICI", "YANI", "KARSISI", "ARKASI", "USTU", "ALTI", "ILCESI", "ILI", "MEVKII", "MEVKI", "UZERI", "BITISIGI", "VE", "KM", "NEAR", "AND"}
CHUNK = re.compile(r" ?[,/\-–] ?|\. |\.?, ?| ?\(")
TITLED = R.TITLES | {"SEHIT", "SEHITLER", "GAZI", "GENERAL", "ALBAY", "HACI", "SEYH", "HANIM", "BEY"}
ALLOWED = TITLED | R.PLACE_WORDS | {"MERKEZ", *"ABCDEFGHIJKLMNOPQRSTUVWXYZ"}         # no names, but common in an address


@dataclass
class Place:
    a: int
    b: int
    whole: bool             # an address, or only a street
    own: bool = True        # False: of a hospital, a company or an authority


def _cells(row, labels):
    """Lists of tokens that stand together: up to a wide gap or a label."""
    cells, inside = [[]], {k for l in labels for k in range(l[0], l[1])}
    for i, tok in enumerate(row.tokens):
        if i in inside:
            cells.append([])
            continue
        if cells[-1] and GAP in row.text[row.tokens[i - 1].b:tok.a]:
            cells.append([])
        cells[-1].append(tok)
    return [c for c in cells if c]


def _small(row, t):
    """"örnek mahallesi güzel sokak no 5 daire 3 izmir": an address without any capital letter. Its words count as names."""
    streets = [i for i, x in enumerate(t) if x.f in TURKISH_STREET - SHORT and not x.cap]
    units = [i for i, x in enumerate(t[:-1]) if x.f in FLAT | {"NO"} and t[i + 1].f[0].isdigit()]
    if len(streets) < 2 or not units or units[-1] < streets[0]:
        return t
    a, b = max(streets[0] - 2, 0), units[-1] + 6
    return [Token(x.f, x.a, x.b, x.cap or a <= i < b) for i, x in enumerate(t)]


def _cues(row, t):
    """{token number: part of an address}"""
    text, n, out = row.text, len(t), {}

    def dot(i):
        return text[t[i].b:t[i].b + 1] == "."

    def digit(i):
        return 0 <= i < n and t[i].f[0].isdigit()

    def named(i):
        """Something with a capital letter or a number in front: "Atatürk Cad.", "1453. Sok."."""
        return i > 0 and (t[i - 1].cap and (t[i - 1].f not in R.NOT_NAME or t[i - 1].f in TITLED | {"MERKEZ"})) and \
            not re.search(r"[:;(,]", text[t[i - 1].b:t[i].a])

    def house_number(i):
        """12 Baker Street: the place of the number, or -1."""
        for k in range(i - 2, max(i - 6, -1), -1):
            if digit(k):
                between = t[k + 1:i]
                return k if all(x.cap or x.f in SMALL for x in between) and len(t[k].f) < 6 and not dot(k) and \
                    not re.search(r"[:;(]", text[t[k].b:t[i].a]) else -1
        return -1

    sure = any(x.f in TURKISH_STREET - SHORT and x.cap for x in t)
    for i, x in enumerate(t):
        raw, f = text[x.a:x.b], x.f
        m = ENDING.fullmatch(f)
        f = m.group(1) if m else f
        follows = text[x.b:t[i + 1].a] if i + 1 < n else ""
        if f in SHORT and raw.isupper() and i and re.search(r"[a-zıçğöşü]", text[t[i - 1].a:t[i - 1].b]):
            continue                               # "severe CAD. No 5"
        if f == "MAH" and raw.isupper() and not dot(i) and (_breaks(row, t, i) or _breaks(row, t, i + 1)):
            continue                               # an abbreviation in a list
        if f in TURKISH_STREET and "ş" not in raw.lower():
            if (x.cap or dot(i) or f in ENDS and named(i)) and (f not in SHORT or dot(i) or sure) and (named(i) or not x.cap and i or i == 0 and (dot(i) or f not in SHORT)):
                out[i] = STREET
        elif f in WORLD_STREET and x.cap and (named(i) or house_number(i) >= 0):
            out[i] = STREET
            if (k := house_number(i)) >= 0:
                out[k] = UNIT
        elif f in NUMBERED and x.cap and house_number(i) >= 0 and (f != "DR" or i + 1 == n or "," in follows or digit(i + 1)):
            out[i] = HOUSE
        elif GERMAN_STREET.fullmatch(f) and x.cap and digit(i + 1) and len(follows) < 3 and (len(f) > 3 or i):
            out[i], out[i + 1] = STREET, UNIT
        elif f in ("RUE", "CALLE") and i + 1 < n and (digit(i - 1) or x.cap):
            out[i] = STREET
            if digit(i - 1):
                out[i - 1] = UNIT
        elif (f in BUILDING or f == "MERKEZI" and i > 1 and t[i - 1].f == "IS") and \
                (x.cap or f == "KOYU") and (named(i) or t[i - 1].f == "IS" and i > 1) and (f != "KOYU" or "ö" in raw.lower()) and not (f == "APT" and digit(i + 1)):
            out[i] = HOUSE
        elif f == "NO" and digit(i + 1) and re.fullmatch(r"[.: ]*", follows):
            out[i] = out[i + 1] = UNIT
        elif f in FLAT and (digit(i + 1) and re.fullmatch(r"[.: ]*(?:NO[.: ]*)?", R.fold(follows)) or digit(i - 1) and f in ("KAT", "FLOOR")):
            out[i] = UNIT
            out[i + 1 if digit(i + 1) else i - 1] = UNIT
        elif f in ("D", "K") and digit(i + 1) and re.fullmatch(r"[.:] ?", follows):
            out[i] = out[i + 1] = UNIT
        elif f in ("BLOK", "BLOCK") and i and x.cap and re.fullmatch(r"[A-Z]?\d{0,2}|\d{1,2}[A-Z]", t[i - 1].f):
            out[i] = out[i - 1] = UNIT
        elif f in PROVINCES and x.cap and (f not in WORDS_TOO or i and "/" in text[t[i - 1].b:x.a]):
            out[i] = CITY
        elif f in CITIES and x.cap:
            out[i] = CITY
        elif re.fullmatch(r"\d{5}", f) and (i + 1 < n and t[i + 1].cap and t[i + 1].f.isalpha() and follows in (" ", ", ", " - ", "-") or
                                            i and t[i - 1].f in STATES or i and out.get(i - 1) == CITY):
            out[i] = POST
        elif f == "BOX" and digit(i + 1) and i:
            out[i] = out[i + 1] = POST
        elif i + 1 < n and UK_POST.fullmatch(R.fold(text[x.a:t[i + 1].b])) and raw.isupper():
            out[i] = out[i + 1] = POST
        elif digit(i) and i and out.get(i - 1) == STREET and len(f) < 5 and re.fullmatch(r"[.,]? ?", text[t[i - 1].b:x.a]) and \
                i + 1 < n and "." not in follows:
            out[i] = UNIT                          # Moda Cad. 5
        elif digit(i) and i and i + 1 == n and out.get(i - 1) == STREET and len(f) < 5:
            out[i] = UNIT
    return out


def _breaks(row, t, k):
    """Does token k start a line that does not have to belong to the line above?"""
    return 0 < k < len(t) and any(t[k - 1].b <= at <= t[k].a and not full for at, full in getattr(row, "seams", ()))


def _strange_line(row, t, i, k, cue):
    """Is there a line between two parts of an address that has nothing of an address? Before a town that may be a district."""
    ends = [at for at, full in getattr(row, "seams", ()) if not full and t[i].b <= at <= t[k].a]
    lines = [[x for x in t[i + 1:k] if a <= x.a < b] for a, b in zip(ends, ends[1:])]
    return any(line and (cue not in (POST, CITY) or line[0].f in R.FIRST_NAMES or {x.f for x in line} & INSTITUTION) for line in lines) or \
        bool(ends) and any(x.f in INSTITUTION for x in t[i + 1:k])


def _spans(row, t):
    """[(first token, last token + 1, parts)] for the pieces of a cell that belong together."""
    t = _small(row, t)
    cues, text = _cues(row, t), row.text
    out, marks = [], sorted(cues)
    while marks:
        first = last = marks.pop(0)
        parts = [cues[first]]
        while marks:
            k = marks[0]
            between = t[last + 1:k]
            if len(between) > 4 or re.search(r"[;(]", text[t[last].b:t[k].a]) or \
                    not all(x.cap or x.f in SMALL or len(between) < 3 and cues[k] in (STREET, UNIT) for x in between) or \
                    any(x.f in R.NOT_NAME - ALLOWED for x in between) or _strange_line(row, t, last, k, cues[k]):
                break
            last = marks.pop(0)
            parts.append(cues[last])
        s, e = first, last + 1
        if cues[first] in (STREET, HOUSE):         # the name of the street stands before it
            while s and first - s < 5 and (t[s - 1].cap or not t[first].cap and first - s < 2) and \
                    (t[s - 1].f not in R.NOT_NAME or t[s - 1].f in TITLED | {"MERKEZ"}) and \
                    not (_breaks(row, t, s) and (s < first or cues[first] != STREET or t[s].f not in TURKISH_STREET)):
                gap = text[t[s - 1].b:t[s].a]
                if re.search(r"[,;:()]", gap) or "." in gap and len(t[s - 1].f) > 3 and not t[s - 1].f.isdigit() and t[s - 1].f not in TITLED:
                    break
                s -= 1
        elif cues[first] in (CITY, POST):          # Kadıköy / İstanbul
            while s and first - s < 3 and t[s - 1].cap and t[s - 1].f.isalpha() and t[s - 1].f not in R.NOT_NAME and \
                    (re.fullmatch(r" ?[/\-,] ?", text[t[s - 1].b:t[s].a]) if s == first else text[t[s - 1].b:t[s].a] == " "):
                s -= 1
        while e < len(t) and t[e].f[0].isdigit() and len(t[e].f) < 5 and re.fullmatch(r" ?[/\-] ?", text[t[e - 1].b:t[e].a]):
            e += 1                                 # No: 5/3
        if e < len(t) and len(t[e].f) == 1 and re.fullmatch(r"[/\-]", text[t[e - 1].b:t[e].a]):
            e += 1                                 # No: 5/A
        k = e                                      # the district and the town at the end
        while k < len(t) and k - e < 4 and not (_breaks(row, t, k) and t[k - 1].f in PROVINCES | COUNTRIES) and t[k].cap and t[k].f.isalpha() and t[k].f not in R.NOT_NAME and \
                re.fullmatch(r" ?[/,\-–]? ?", text[t[k - 1].b:t[k].a]):
            k += 1
        while e < k < len(t) and not _breaks(row, t, k) and any(_breaks(row, t, n) for n in range(e, k)):
            k -= 1                                 # only whole lines
        stroke = any("/" in text[t[n - 1].b:t[n].a] for n in range(e + 1, k))
        if k == e and not t[first].cap and len(t) - e in (1, 2) and all(x.f.isalpha() for x in t[e:]):
            e = len(t)                             # everything in small letters
        elif k > e and (stroke or parts[-1] == POST or t[k - 1].f in COUNTRIES or
                      k == len(t) and k - e < 3 and UNIT in parts and t[e].f not in R.FIRST_NAMES):
            e = k
        for k in range(e, min(e + 3, len(t))):     # "... Daire 3 Bornova İzmir'de"
            if t[k].f in R.NOT_NAME - ALLOWED or not t[k].cap or text[t[k - 1].b:t[k].a] not in (" ", "/", " / ", "-", " - ", ", "):
                break
            if t[k].f in PROVINCES and UNIT in parts:
                e = k + 1
                parts.append(CITY)
                break
        left = t[e:]                               # "... Merkez Binası Kat 2, Defne / Hatay": all up to the province
        if 1 < len(left) < 10 and left[-1].f in PROVINCES and "/" in text[left[-2].b:left[-1].a] and \
                all((x.cap or x.f in ("VE", "KARSISI", "YANI")) and x.f not in R.NOT_NAME - ALLOWED - {"VE"} for x in left):
            e, marks = len(t), []
            parts.append(CITY)
        elif len(left) == 1 and left[0].f in PROVINCES:
            e = len(t)
            parts.append(CITY)
        out.append((s, e, parts))
    return out


def _whole(parts):
    """Is this an address? It takes a street or a building and one more thing."""
    kinds = set(parts)
    if STREET in kinds:
        return len(kinds) > 1 or parts.count(STREET) > 1
    return HOUSE in kinds and len(kinds) > 1


def _wide(row, t, s, e, parts):
    """Once this is an address, the words behind the next commas belong to it as well: district, town, country. The same
    goes for the name of a building or a quarter in front."""
    text = row.text

    def chunk(k, step):
        """The words from token k up to the next comma."""
        got = []
        while 0 <= k < len(t) and len(got) < 5 and (t[k].cap or t[k].f in LINKS and got or t[k].f in SMALL) and \
                (t[k].f not in R.NOT_NAME - ALLOWED or t[k].f in LINKS) and t[k].f not in MONTHS:
            got.append(k)
            n = k + step
            if not 0 <= n < len(t):
                break
            gap = text[t[k].b:t[n].a] if step > 0 else text[t[n].b:t[k].a]
            if gap != " ":
                break
            k = n
        else:
            if len(got) == 5 or 0 <= k < len(t):
                return []                          # goes on with other words: not a part of the address
        return got

    def postal(k):
        return k + (k < len(t) and bool(re.fullmatch(r"\d{4,6}", t[k].f)) and bool(re.fullmatch(r"[ ,\-–/]{1,3}", text[t[k - 1].b:t[k].a])))

    k = best = postal(e)
    while k < len(t) and CHUNK.fullmatch(text[t[k - 1].b:t[k].a]) and k - e < 12:
        got = chunk(k, 1)
        if not got or t[got[0]].f in R.FIRST_NAMES and len(got) in (2, 3) and t[got[-1]].f not in PROVINCES | COUNTRIES and \
                not t[got[-1]].f[0].isdigit():
            last = t[k]                            # "..., İzmir adresinde": only the town
            if last.f in PROVINCES | CITIES | COUNTRIES and last.cap:
                best = k + 1
            break
        k = got[-1] + 1
        end = {t[n].f for n in got}
        if end & (PROVINCES | CITIES | COUNTRIES | STATES) or any(re.fullmatch(r"\d{4,6}", f) for f in end) or k == len(t):
            best = k
    while best < len(t) and t[best].f in PROVINCES | COUNTRIES and t[best].cap and \
            re.fullmatch(r" ?[,/\-–(]? ?", text[t[best - 1].b:t[best].a]):
        best += 1
    e = postal(best)
    while s and re.fullmatch(r",? ?|[/\-]", text[t[s - 1].b:t[s].a]) and "," in text[t[s - 1].b:t[s].a]:
        got = chunk(s - 1, -1)
        words = [t[n].f for n in reversed(got)]
        if not got or len(got) > 4 or words[0] in R.FIRST_NAMES or set(words) & OWNER:
            break
        s = got[-1]
    return s, e


def find(rows, labels, people, cells, wide=True):
    """{id(row): [Place]} for the rows of one page. labels: function row -> labels. people: ids of rows with a person.
    cells: the pieces of the page. wide: take in everything around an address that belongs to it."""
    found, spans, chained, number = {}, [], set(), {id(row): n for n, row in enumerate(rows)}

    def look(row, chain):
        group = []
        for t in _cells(row, [] if chain else labels(row)):
            for s, e, parts in _spans(row, t):
                group.append([row, t, s, e, parts, _whole(parts)])
        for _ in range(2):                         # an address of several lines
            for p, q in zip(group, group[1:]):
                if p[5] != q[5] and p[1] is q[1] and _stacked(p, q) or not p[5] and _stacked(p, q) and _whole(p[4] + q[4]):
                    p[5] = q[5] = True
        spans.extend(group)

    def row_text(p, a, b):
        return any(a <= x.a < b for x in p.row.tokens)

    for chain in flow.chains(cells):               # lines that go on in the next one, up to a label
        run = []
        for p in chain + [None]:
            labs = [l for l in labels(p.row) if l[3] < p.b and l[4] > p.a] if p else []
            if p and not labs:
                run.append(p)
                continue
            if p and row_text(p, p.a, labs[0][3]):
                run.append(flow.part(p, p.a, labs[0][3]))
            if len(run) > 1:
                look(flow.Joined(run), True)
                chained |= {(id(q.row), q.a) for q in run}
            run = [flow.part(p, labs[-1][4], p.b)] if p and row_text(p, labs[-1][4], p.b) else []
    for row in rows:
        starts = {q.a for q in cells if q.row is row and (id(row), q.a) in chained} if row.flat else ()
        if starts:
            for q in cells:
                if q.row is row and q.a not in starts:
                    look_at = _part(row, q)
                    if look_at:
                        look(look_at, True)
        else:
            look(row, False)

    for row, t, s, e, parts, whole in spans:
        joined = isinstance(row, flow.Joined)
        if not whole:
            if any(x.f in TURKISH_STREET - {"MAHALLE", "CADDE"} | WORLD_STREET for x in t[s:e]) and e - s > 1 and STREET in parts:
                for r, a, b in row.split(t[s].a, t[e - 1].b) if joined else [(row, t[s].a, t[e - 1].b)]:
                    found.setdefault(id(r), []).append(Place(a, b, False))
            continue
        first, start, _ = row.split(t[s].a, t[s].b)[0] if joined else (row, t[s].a, 0)
        sentence = None
        if s and not t[s - 1].cap and joined:      # in running text: only what stands in front in the same sentence
            begin = max(row.text.rfind(x, 0, t[s].a) for x in (". ", "; ", "? "))
            sentence = [x for x in t[:s] if x.a > begin] if not COMPANY.search(row.f[max(begin, 0):t[s].a]) else None
        own = _own(rows, number[id(first)], first, start, people, sentence)
        if wide and own:
            s, e = _wide(row, t, s, e, parts)
        for r, a, b in row.split(t[s].a, t[e - 1].b) if joined else [(row, t[s].a, t[e - 1].b)]:
            found.setdefault(id(r), []).append(Place(a, b, True, own))
    return found


def end_of(row, a, b):
    """Where the address ends that starts at a, or None."""
    t = [x for x in row.tokens if a <= x.a < b]
    for s, e, parts in _spans(row, t):
        if _whole(parts) and s < 3:
            return t[_wide(row, t, s, e, parts)[1] - 1].b
    return None


def _part(row, piece):
    """One cell of a row, for the cells that do not go on in the next line."""
    return flow.Joined([piece]) if piece.words() else None


def _stacked(p, q):
    """Does q start in the line below, right where p ends?"""
    row, t = p[0], p[1]
    return isinstance(row, flow.Joined) and q[2] == p[3] and any(t[p[3] - 1].b <= at <= t[q[2]].a for at, _ in row.seams)


def _own(rows, n, row, a, people, sentence=None):
    """False: the address of a hospital, a company or an authority. sentence: the text in front, inside a paragraph."""
    near = {x.f for x in row.tokens}
    if near & HOME:
        return True
    if sentence is not None:
        words = {x.f for x in sentence}
        return bool(words & HOME) or not {x.f for x in sentence if x.cap} & INSTITUTION
    if {x.f for x in row.tokens if x.b <= a and x.cap} & INSTITUTION or COMPANY.search(row.f[:a]):
        return False
    if id(row) not in people:
        for other in reversed(rows[max(0, n - 3):n]):
            if id(other) in people or {x.f for x in other.tokens} & HOME:
                break
            if {x.f for x in other.tokens if x.cap} & INSTITUTION or COMPANY.search(other.f):
                return False
    return True
