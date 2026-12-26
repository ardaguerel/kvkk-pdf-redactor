"""Names and addresses that go on in the next line, names from Asia, historic Turkish names. Everything is invented or
belongs to history."""
import pymupdf
import pytest

from redactor.detect import Detector, Options
from redactor.pages import read_digital
from test_places import find, taped

HOME = "Örnek Mah. Güzel Sok. Deneme Apartmanı No: 7 Kat: 2 D: 9 34710 Kadıköy / İstanbul"


@pytest.mark.parametrize("text, parts", [
    ("Kontrole eşi Ayşe\nYılmaz ile geldi.", ["Ayşe", "Yılmaz"]),
    ("Kontrole eşi Ayşe\nNur Yılmaz ile geldi.", ["Ayşe", "Nur Yılmaz"]),
    ("The form was signed by Anna\nKowalska in the clinic.", ["Anna", "Kowalska"]),
    ("Formu imzalayan Ke-\nmal Yılmaz eve gitti.", ["Ke", "mal Yılmaz"]),
    ("Hasta Adı Soyadı: Ayşe\nDenemegil\nProtokol: ABC-123", ["Ayşe", "Denemegil"])])
def test_name_over_a_line_end(text, parts):
    assert taped(text) == parts


@pytest.mark.parametrize("text", [
    "Hastayı bugün Uzm. Dr. Kerem\nYılmaz muayene etti.",
    "Hastayı bugün Uzm. Dr.\nKerem Yılmaz muayene etti.",
    "İlaç hastaya Ayşe\nHastanesi eczanesinden verildi."])
def test_line_end_makes_no_patient(text):
    assert not taped(text)


def _parts(words, k):
    return " ".join(words[:k]), " ".join(words[k:])


@pytest.mark.parametrize("k", range(1, len(HOME.split())))
def test_address_broken_anywhere(k):
    """Every word of the address is taped, wherever the line ends."""
    first, second = _parts(HOME.split(), k)
    text = f"Hasta {first}\n{second} adresinde yaşıyor."
    got = " ".join(taped(text)).split()
    assert [w for w in HOME.split() if len(w) > 1 and w.strip(":") not in " ".join(got)] == []
    assert "Hasta" not in got and "adresinde" not in got


def test_whole_address_from_the_building_to_the_country():
    for a in ("Deneme Plaza Örnek Mah. Güzel Cad. No: 7 34710 Kadıköy İstanbul Türkiye",
              "Flat 3, 12 Example House, Baker Street, London NW1 6XE, United Kingdom"):
        assert taped(f"Hasta: Ayşe Yılmaz\n{a}")[-1] == a


def _covered(html, width):
    """Words of a real page, set with this width: {word: taped}. The words to find are blue."""
    doc = pymupdf.open()
    doc.new_page().insert_htmlbox((50, 40, 50 + width, 800), html.replace("<u>", "<span style='color:#0000ff'>").replace(
        "</u>", "</span>"))
    page = pymupdf.open("pdf", doc.tobytes())[0]
    boxes = [pymupdf.Rect(q) for h in Detector(Options()).run([read_digital(page, 0)]) if h.tape for q in h.rects]
    out = []
    for block in page.get_text("dict")["blocks"]:
        for span in (s for line in block.get("lines", ()) for s in line["spans"] if s["text"].strip()):
            r = pymupdf.Rect(span["bbox"])
            covered = sum((r & b).width for b in boxes if (r & b).height > r.height / 2) / r.width
            out.append((span["text"].strip(), span["color"] == 255, covered))
    return out


@pytest.mark.parametrize("align", ["left", "justify", "center"])
@pytest.mark.parametrize("width", [170, 230, 330])
def test_wrapped_paragraph_in_a_real_pdf(align, width):
    out = _covered(f"<p style='text-align:{align}'>Hasta <u>Canan Denemegil</u>, <u>{HOME}</u> adresinde yaşıyor ve kontrole "
                   "eşi <u>Hüseyin Yılmaz</u> ile birlikte geliyor.</p>", width)
    assert [t for t, secret, c in out if secret and c < 0.75] == []
    assert [t for t, secret, c in out if not secret and c > 0.3] == []


def test_narrow_table_in_a_real_pdf():
    rows = "".join(f"<tr><td><u>{n}</u></td><td><u>{HOME}</u></td><td>Uygun</td></tr>"
                   for n in ("Canan Denemegil", "Hüseyin Nurten Yılmaz", "Ayşe Örnekçi"))
    out = _covered(f"<table border='1' cellpadding='3'><tr><th>Adı Soyadı</th><th>Adres</th><th>Sonuç</th></tr>{rows}</table>",
                   300)
    assert [t for t, secret, c in out if secret and c < 0.7] == []
    assert [t for t, secret, c in out if t == "Uygun" and c > 0.3] == []


@pytest.mark.parametrize("name", [
    "Li Wei", "Zhang Xiaoming", "Wang Fang", "Kim Min-jun", "Park Ji-woo", "Nguyen Van An", "Tran Thi Mai",
    "Tanaka Hiroshi", "Yuki Sato", "Priya Sharma", "Rajesh Kumar", "Muhammad Iqbal", "Siti Rahayu"])
def test_names_from_asia(name):
    assert taped(f"The patient {name} was seen today.") == [name]
    assert taped(f"Kontrole komşusu {name} ile geldi.") == [name]


@pytest.mark.parametrize("name", [
    "Mustafa Kemal Atatürk", "Mimar Sinan", "Yunus Emre", "Evliya Çelebi", "Fatih Sultan Mehmet", "Namık Kemal",
    "Halide Edip Adıvar", "Abdülhak Hamit Tarhan"])
def test_historic_names(name):
    assert " ".join(taped(f"Metinde {name} adı geçiyor.")) in (name, name.replace("Sultan ", ""), name.replace("Mimar ", ""))


@pytest.mark.parametrize("text", [
    "Every SAE is sent to the IRB and the IEC within a day.",
    "Örnek Eğitim ve Araştırma Hastanesi Tıbbi Onkoloji Kliniği",
    "The long wait in the can made the test run too long.",
    "Tedavi sultan otu ile değil, ilaçla yapıldı."])
def test_no_name(text):
    assert not find(text) or not taped(text)


@pytest.mark.parametrize("text, name", [
    ("We saw Anna Kowalska in the clinic.", "Anna Kowalska"), ("We saw Anna Kowalska as planned.", "Anna Kowalska"),
    ("Dün Ayşe Yılmaz kliniğimize başvurdu.", "Ayşe Yılmaz"), ("Ayşe Yılmaz dün Örnek Hastanesi'ne geldi.", "Ayşe Yılmaz"),
    ("We saw Anna Kowalska in Hospital.", "Anna Kowalska")])
def test_person_in_front_of_a_clinic(text, name):
    assert taped(text) == [name]


def test_place_named_after_a_person_stays():
    for text in ("Dün Ayşe Yılmaz Kliniğine gitti.", "She went to the Anna Kowalska Clinic.", "Ayşe Yılmaz Eğitim ve Araştırma Hastanesi"):
        assert not taped(text)


def test_patient_and_doctor_with_the_same_surname():
    text = "Ayşe Denemegil dün geldi.\nDenemegil bugün taburcu oldu.\nDr. Kerem Denemegil\nDr. Denemegil imzaladı."
    assert taped(text) == ["Ayşe Denemegil", "Denemegil"]
    assert not taped("Dr. Kerem Denemegil\nKerem Denemegil imzaladı.\nDenemegil geldi.")
