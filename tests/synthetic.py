"""Invented documents for the tests. No real person, study or institution.

python tests/synthetic.py FOLDER   writes all of them, digital and as scans.
"""
import io
import os
import random
import sys
from dataclasses import dataclass, field

import numpy as np
import pymupdf
import zxingcpp
from PIL import Image, ImageFilter

FIRST = "Ayşe Çağla İbrahim Gülşen Oğuz Şükrü Işıl Müge Yiğit Zübeyde Mehmet Fatma Hüseyin Emine".split()
LAST = "Yılmaz Öztürk Çelik Şahin Işık Güneş Doğan Kılıç Aydın Koç Türkoğlu Sarıkaya Büyükçelebi Uğurlu".split()
CSS = """* {font-family: sans-serif; font-size: 10px;} td {padding: 3px 14px 3px 0;} h3 {font-size: 13px;}
.b td {border: 0.5px solid #888; padding: 3px 8px;}"""


def tckn(rnd):
    d = [rnd.randint(1, 9)] + [rnd.randint(0, 9) for _ in range(8)]
    d.append((sum(d[0:9:2]) * 7 - sum(d[1:8:2])) % 10)
    d.append(sum(d) % 10)
    return "".join(map(str, d))


@dataclass
class Sample:
    kind: str
    pdf: bytes
    secret: dict                    # must be gone: {what: text}
    keep: list = field(default_factory=list)      # must still be there


class Maker:
    def __init__(self, seed):
        r = self.r = random.Random(seed)
        self.first, self.last = r.choice(FIRST), r.choice(LAST)
        self.name = f"{self.first} {self.last}"
        self.id = tckn(r)
        self.birth = f"{r.randint(1, 28):02d}.{r.randint(1, 12):02d}.{r.randint(1938, 2001)}"
        self.phone = f"0{r.randint(530, 555)} {r.randint(200, 999)} {r.randint(10, 99)} {r.randint(10, 99)}"
        self.mail = f"kisi{r.randint(100, 999)}@example.com"
        self.record = str(r.randint(1000000, 9999999))
        self.admission = str(r.randint(20000000, 29999999))
        self.study, self.subject = "ABC-123-001", f"90{r.randint(1, 9)}-{r.randint(1, 60):03d}"
        self.doctor = r.choice(["Deniz Örnek", "Selin Kurmaca", f"Kerem {self.last}"])     # sometimes same surname
        self.city = "Örnek Mah. Deneme Sok. No: 5 D: 3"

    def code(self, text, kind=None):
        img = np.array(zxingcpp.create_barcode(text, kind or zxingcpp.BarcodeFormat.QRCode).to_image(scale=4))
        if img.ndim == 2:
            img = np.repeat(img[:, :, None], 3, 2)
        img = np.ascontiguousarray(img.astype(np.uint8))
        return pymupdf.Pixmap(pymupdf.csRGB, img.shape[1], img.shape[0], img.tobytes(), False).tobytes("png")

    def _page(self, html, codes=()):
        doc = pymupdf.open()
        p = doc.new_page()
        p.insert_htmlbox((50, 45, 545, 800), html, css=CSS)
        for rect, data in codes:
            p.insert_image(rect, stream=data)
        return doc

    def base(self):
        return {"name": self.name, "id": self.id, "birth": self.birth}

    def letter(self):
        html = f"""<h3>EPİKRİZ RAPORU (KURGUSAL)</h3><table>
        <tr><td>Hasta Adı Soyadı</td><td>: {self.name}</td><td>Protokol No</td><td>: {self.admission}</td></tr>
        <tr><td>T.C. Kimlik No</td><td>: {self.id}</td><td>Dosya No</td><td>: {self.record}</td></tr>
        <tr><td>Doğum Tarihi</td><td>: {self.birth}</td><td>Cinsiyet</td><td>: Kadın</td></tr>
        <tr><td>Telefon</td><td>: {self.phone}</td><td>Yatış Tarihi</td><td>: 03.11.2026</td></tr></table>
        <p>Çalışma Protokol No: {self.study} &nbsp; Gönüllü No: {self.subject}</p>
        <p>Hastamız {self.name} vizit 3 için başvurdu. Sayın {self.last} genel durumunun iyi olduğunu belirtti.
        {self.first} Hanım'ın kontrolleri 17.11.2026 tarihinde yapılacaktır.</p>
        <p>Hemoglobin 12,4 g/dL, trombosit 210.000 /mm3, kreatinin 0,8 mg/dL. Tutar 5.321.234.567 TL.</p>
        <p>Sorumlu Araştırmacı: Prof. Dr. {self.doctor}</p><p>Uzm. Dr. {self.doctor} tarafından onaylandı.</p>"""
        doc = self._page(html, [((440, 640, 520, 720), self.code(f"HASTA:{self.id}"))])
        s = self.base() | {"phone": self.phone, "record": self.record, "protocol": self.admission}
        return Sample("letter", doc.tobytes(), s,
                      [self.study, self.subject, "03.11.2026", "17.11.2026", "5.321.234.567", "Dr. " + self.doctor])

    def lab(self):
        html = f"""<h3>LABORATUVAR SONUÇ RAPORU (KURGUSAL)</h3><table class=b>
        <tr><td>Adı Soyadı</td><td>TC Kimlik No</td><td>Doğum Tarihi</td><td>Protokol No</td></tr>
        <tr><td>{self.name.upper().replace('I', 'I')}</td><td>{self.id}</td><td>{self.birth}</td><td>{self.admission}</td></tr>
        </table><table><tr><td>Baba Adı: Hasan</td><td>İsteyen Doktor: Doç. Dr. {self.doctor}</td></tr></table>
        <table class=b><tr><td>Test</td><td>Sonuç</td><td>Birim</td><td>Referans</td></tr>
        <tr><td>Glukoz</td><td>96</td><td>mg/dL</td><td>70 - 100</td></tr>
        <tr><td>ALT</td><td>21</td><td>U/L</td><td>0 - 41</td></tr>
        <tr><td>Sodyum</td><td>139</td><td>mmol/L</td><td>136 - 145</td></tr></table>
        <p>Numune kabul: 04.11.2026 08:41 &nbsp; Rapor: 04.11.2026 13:05</p>"""
        doc = self._page(html, [((380, 700, 540, 745), self.code(self.admission, zxingcpp.BarcodeFormat.Code128))])
        s = self.base() | {"protocol": self.admission, "relative": "Hasan"}
        s["name"] = self.name.upper()
        return Sample("lab", doc.tobytes(), s, ["Glukoz", "136 - 145", "04.11.2026 08:41", "Dr. " + self.doctor])

    def consent(self):
        html = f"""<h3>BİLGİLENDİRİLMİŞ GÖNÜLLÜ OLUR FORMU (KURGUSAL)</h3>
        <p>Protokol No: {self.study} &nbsp;&nbsp; Tarama No: {self.subject}</p>
        <p>Yukarıdaki bilgileri okudum. Bu koşullarda söz konusu araştırmaya katılmayı kabul ediyorum.</p>
        <p><b>Gönüllünün</b></p><p>Adı Soyadı: {self.name}</p><p>Adres: {self.city}<br>Çankaya / Ankara</p>
        <p>Tel: {self.phone}</p><p>E-posta: {self.mail}</p><p>Tarih: 05.11.2026 &nbsp; İmza:</p>
        <p><b>Araştırmacının</b></p><p>Adı Soyadı: Uzm. Dr. {self.doctor}</p><p>Tarih: 05.11.2026 &nbsp; İmza:</p>
        <p><b>Tanığın</b></p><p>Adı Soyadı: Nurten Deneme</p><p>Tarih: 05.11.2026 &nbsp; İmza:</p>"""
        s = {"name": self.name, "address": "Deneme Sok", "city": "Çankaya", "phone": self.phone, "mail": self.mail,
             "witness": "Nurten Deneme"}
        return Sample("consent", self._page(html).tobytes(), s,
                      [self.study, self.subject, "05.11.2026", "Dr. " + self.doctor])

    def english(self):
        html = f"""<h3>DISCHARGE SUMMARY (FICTIONAL)</h3><table>
        <tr><td>Patient Name:</td><td>{self.name}</td></tr><tr><td>Date of Birth:</td><td>{self.birth}</td></tr>
        <tr><td>National ID:</td><td>{self.id}</td></tr><tr><td>MRN:</td><td>{self.record}</td></tr>
        <tr><td>Protocol No:</td><td>{self.study}</td></tr><tr><td>Subject ID:</td><td>{self.subject}</td></tr></table>
        <p>{self.name} was seen by Dr. {self.doctor} on 06 Nov 2026. Mr. {self.last}'s blood pressure was 130/80.</p>"""
        s = self.base() | {"record": self.record}
        return Sample("english", self._page(html).tobytes(), s,
                      [self.study, self.subject, "06 Nov 2026", "130/80", "Dr. " + self.doctor])

    def all(self):
        return [self.letter(), self.lab(), self.consent(), self.english()]


def places(sample, page=0):
    """True positions of every planted item: [(what, rect, must_be_taped)]"""
    p = pymupdf.open("pdf", sample.pdf)[page]
    out = [(k, r, True) for k, v in sample.secret.items() for r in p.search_for(v)]
    out += [("keep", r, False) for v in sample.keep for r in p.search_for(v)]
    words = p.get_text("words")
    for i, w in enumerate(words):                  # one name on its own
        if i and words[i - 1][4] in ("Sayın", "Mr."):
            out.append(("alone", pymupdf.Rect(w[:4]), True))
        if i + 1 < len(words) and words[i + 1][4].startswith("Hanım"):
            out.append(("alone", pymupdf.Rect(w[:4]), True))
    return out


def on_scan(rect, page_rect, angle):
    """Where a rectangle of the digital page lies on the page made by scan()."""
    m = pymupdf.Matrix(1, 1).prerotate(angle)
    full = pymupdf.Rect(page_rect).transform(m)
    k = min(page_rect.width / full.width, page_rect.height / full.height)
    q = pymupdf.Rect(rect).quad.transform(m)
    dx, dy = (page_rect.width - k * full.width) / 2, (page_rect.height - k * full.height) / 2
    return [pymupdf.Point((p.x - full.x0) * k + dx, (p.y - full.y0) * k + dy) for p in (q.ul, q.ur, q.lr, q.ll)]


def darkness(page, corners, dpi=150):
    """Share of black pixels along the middle of a text line, between its two ends."""
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY)
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)
    ul, ur, lr, ll = corners
    hits = n = 0
    for u in np.linspace(0.02, 0.98, 60):
        for v in (0.35, 0.5, 0.65):
            top, bot = ul + (ur - ul) * u, ll + (lr - ll) * u
            q = (top + (bot - top) * v) * (dpi / 72)
            n += 1
            hits += a[min(int(q.y), pix.h - 1), min(int(q.x), pix.w - 1)] < 40
    return hits / n


def scan(pdf, dpi=200, angle=0.7, noise=14, quality=65, seed=0, text_layer=None):
    """Turns a digital PDF into a simulated scan. text_layer=N adds an invisible layer, N points too low."""
    rng = np.random.default_rng(seed)
    src, out = pymupdf.open("pdf", pdf), pymupdf.open()
    for page in src:
        big = pymupdf.open()
        q = big.new_page(width=page.rect.width, height=page.rect.height)
        m = pymupdf.Matrix(300 / 72, 300 / 72)
        q.insert_image(q.rect, pixmap=page.get_pixmap(matrix=m))
        pix = q.get_pixmap(matrix=pymupdf.Matrix(dpi / 72, dpi / 72).prerotate(angle), colorspace=pymupdf.csGRAY)
        a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w].astype(np.int16)
        a = np.clip(a * 0.92 + 12 + rng.normal(0, noise, a.shape), 0, 255).astype(np.uint8)
        g = pymupdf.Pixmap(pymupdf.csGRAY, pix.w, pix.h, a.tobytes(), False)
        p = out.new_page(width=page.rect.width, height=page.rect.height)
        p.insert_image(p.rect, stream=g.tobytes("jpeg", jpg_quality=quality))
        if text_layer is not None:
            tw = pymupdf.TextWriter(p.rect)
            for w in page.get_text("words"):
                tw.append((w[0], w[3] - 2 + text_layer), w[4], fontsize=9)
            tw.write_text(p, render_mode=3)
    return out.tobytes()


def photo(pdf, long=2000, turn=5.0, shadow=0.5, seed=0):
    """Page 1 as a phone photo: lying askew on a dark table, with a shadow over it, slightly blurred and grainy.
    Returns the picture and a function that says where a point of the page lies in it."""
    pix = pymupdf.open("pdf", pdf)[0].get_pixmap(dpi=250)
    page = Image.frombytes("RGB", (pix.w, pix.h), pix.samples)
    w, h = int(long * 0.75), long
    k = min(0.88 * w / page.width, 0.88 * h / page.height)
    small = page.resize((int(page.width * k), int(page.height * k)), Image.LANCZOS)
    table = Image.new("RGB", (w, h), (96, 74, 58))
    table.paste(small, ((w - small.width) // 2, (h - small.height) // 2))
    table = table.rotate(-turn, Image.BICUBIC, fillcolor=(96, 74, 58)).filter(ImageFilter.GaussianBlur(long / 2700))
    a = np.asarray(table).astype(np.float32)
    x = np.linspace(0, 1, w)[None, :] + 0.4 * np.linspace(0, 1, h)[:, None]
    a *= (1 - shadow / (1 + np.exp(-(x - 0.75) * 9)))[..., None]
    a += np.random.default_rng(seed).normal(0, 5, (h, w, 1))
    c, s = np.cos(np.radians(turn)), np.sin(np.radians(turn))

    def place(x, y):
        x, y = x * 250 / 72 * k - small.width / 2, y * 250 / 72 * k - small.height / 2
        return w / 2 + x * c - y * s, h / 2 + x * s + y * c

    return Image.fromarray(a.clip(0, 255).astype(np.uint8)), place


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else "samples"
    os.makedirs(folder, exist_ok=True)
    for i in range(3):
        for s in Maker(i).all():
            for name, data in ((f"{s.kind}{i}.pdf", s.pdf), (f"{s.kind}{i}_scan.pdf", scan(s.pdf, seed=i))):
                with open(os.path.join(folder, name), "wb") as f:
                    f.write(data)
    print("written to", os.path.abspath(folder))
