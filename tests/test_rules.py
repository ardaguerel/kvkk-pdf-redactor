import random

import pytest

from redactor import rules as R
from synthetic import tckn


def test_fold_keeps_length():
    s = "Şükrü İğdır’ın ÇAĞLA ıİ âîû ß"
    assert len(R.fold(s)) == len(s)
    assert R.fold("Şükrü İğdır") == R.fold("ŞÜKRÜ İĞDIR") == "SUKRU IGDIR"


def test_id_number():
    rnd = random.Random(1)
    for _ in range(200):
        d = tckn(rnd)
        assert R.tckn_ok(d)
        assert not R.tckn_ok(d[:10] + str((int(d[10]) + 1) % 10))
    assert not R.tckn_ok("01234567890")


def test_iban():
    assert R.iban_ok("TR33 0006 1005 1978 6457 8413 26")
    assert not R.iban_ok("TR33 0006 1005 1978 6457 8413 27")


@pytest.mark.parametrize("s", ["0532 123 45 67", "05321234567", "+90 532 123 45 67", "0 (532) 123 45 67",
                               "532 123 45 67", "0212 123 45 67", "+49 351 1234567"])
def test_phone(s):
    assert R.phone_ok(s)


@pytest.mark.parametrize("s", ["5.321.234.567", "03.11.2026", "210.000", "1234567", "12345678901"])
def test_not_a_phone(s):
    assert not R.phone_ok(s)


@pytest.mark.parametrize("s", ["ABC-123-001", "1084-001", "AB1234-C-0305", "101-003"])
def test_study_codes(s):
    assert R.looks_like_study_code(s)


@pytest.mark.parametrize("s", ["20261234", "2026/1234", "H1234567", "12.345.678"])
def test_hospital_numbers(s):
    assert not R.looks_like_study_code(s)


def _taped(text):
    from redactor.detect import Detector, Options
    from redactor.pages import Row, Word
    x, words = 0, []
    for w in text.split():
        words.append(Word(w, [(x + 5 * i, 0, x + 5 * i + 5, 10) for i in range(len(w))], False))
        x += 5 * len(w) + 3
    return [h.text for h in Detector(Options()).run([[Row(0, words)]]) if h.tape]


def test_names_of_all_regions_without_a_label():
    for name in ("Gizem Yılmaz", "Berfin Kaya", "Rojda Çelik", "Şervan Aydın", "Ahmad Haddad", "Olena Petrova", "Erkan Koç", "HIDIR ŞAHİN"):
        assert _taped(f"Vizit 3 öncesinde {name} telefonla arandı.") == [name], name


def test_everyday_words_that_are_also_names():
    for text in ("Demir Eksikliği Anemisi", "Karın Ağrısı ve bulantı", "Sabit Doz uygulandı", "Güven Aralığı %95", "Ağır Advers Olay",
                 "Kasım Vizitleri", "Işın Tedavisi", "Hava Yolu açık"):
        assert _taped(text) == [], text
    assert _taped("Kontrole gelen Demir Bey iyi.") == ["Demir"]


def _pages(*lines):
    """Lines of an invented page; | starts the next column."""
    from redactor.detect import Detector, Options
    from redactor.pages import Row, Word
    rows = []
    for y, line in enumerate(lines):
        words, x = [], 0
        for c, cell in enumerate(line.split("|")):
            x = max(x + 20, c * 130)
            for w in cell.split():
                words.append(Word(w, [(x + 5 * i, 20 * y, x + 5 * i + 5, 20 * y + 10) for i in range(len(w))], False))
                x += 5 * len(w) + 3
        rows.append(Row(0, words))
    return [h.text for h in Detector(Options()).run([rows]) if h.tape]


def test_first_name_and_surname_in_separate_fields():
    assert _pages("Adı : Zorblat", "Soyadı : Quibble", "Kontrole Quibble geldi.") == ["Zorblat", "Quibble", "Quibble"]
    assert _pages("First Name: Zorblat|Last Name: Quibble") == ["Zorblat", "Quibble"]
    assert _pages("Adı|Soyadı|Yaş", "Zorblat|Quibble|45") == ["Zorblat", "Quibble"]
    for line in ("Hastane Adı: Büyük Klinik", "İlaç Adı: Parasetamol Tablet", "Study Name: Great Trial", "Adı: Kurgu Hastanesi",
                 "Hasta: Onam verdi", "Patient: Stable since Visit 2"):
        assert _pages(line) == [], line


def test_every_line_of_a_patient_list():
    names = ["Zorblat Quibble", "Berfu Tuhaf", "Wexil Morbo", "Hadel Rubin", "Pervo Lindak"]
    got = _pages("Sıra|Adı Soyadı|Doğum Tarihi|Vizit Tarihi", *(f"{i}|{n}|0{i}.02.1966|0{i}.03.2026" for i, n in enumerate(names, 1)))
    assert set(names) <= set(got) and sum("1966" in x for x in got) == 5 and not any("2026" in x for x in got)
    assert _pages("Adı Soyadı|Görevi", "Zorblat Quibble|Eczacı", "Wexil Morbo|Eczacı") == ["Zorblat Quibble", "Wexil Morbo"]
    assert _pages("Araştırmacı|Adı Soyadı", "1|Zorblat Quibble", "2|Wexil Morbo") == []            # staff


@pytest.mark.parametrize("line, value", [
    ("D.T.: 03.03.1965", "03.03.1965"), ("Doğum Yılı: 1965", "1965"), ("Doğum Tarihi / Yaş: 03.03.1965 / 61", "03.03.1965"),
    ("03.03.1965 doğumlu hasta", "03.03.1965"), ("Hasta No: 12 345 678", "12 345 678"), ("TC: 100-000-001-46", "100-000-001-46"),
    ("Not: 5321234567", "5321234567"), ("Not: (212) 123 45 67", "(212) 123 45 67"), ("YILMAZ, Berfin geldi", "YILMAZ, Berfin"),
    ("Zorblat Tuhafoğlu geldi", "Zorblat Tuhafoğlu"), ("Oğlu Berke arandı", "Berke")])
def test_more_ways_to_write_it(line, value):
    assert _pages(line) == [value]


def test_not_a_birth_date():
    assert _pages("DT: 180 ms", "Protokol No / Tarih: 1234567 / 01.02.2026") == ["1234567"]


@pytest.mark.parametrize("name", [
    "John Smith", "Mary O'Brien", "Hans Müller", "Jürgen Schröder", "François Lefèvre", "María José García", "Giulia Rossi",
    "Piotr Kowalski", "Björn Åkesson", "Olena Shevchenko", "Dmitry Ivanov", "Mohammed Al-Hassan", "Fatima Benali", "Priya Sharma",
    "Nguyen Van Minh", "Wei Zhang", "Kim Min-jun", "Yuki Tanaka", "Ludwig van der Berg", "Carlos de la Cruz", "Nikos Papadopoulos"])
def test_foreign_names_without_a_label(name):
    assert _pages(f"The visit of {name} was postponed.") == [name]
    assert _pages(f"Dün {name} polikliniğe geldi.") == [name]


def test_what_looks_like_a_foreign_name():
    for line in ("Kaplan-Meier curves and the Cox model were used.", "Parkinson disease and Down syndrome were excluded.",
                 "The New England Journal of Medicine", "Declaration of Helsinki, Good Clinical Practice", "Van, Bitlis ve Muş illeri",
                 "Grade 3 toxicity in Arm B after Cycle 2", "Royal Marsden Hospital"):
        assert _pages(line) == [], line


def test_surname_alone_after_the_full_name():
    got = _pages("Dün Hans Schröder polikliniğe geldi.", "Kontrol için Schröder yarın aranacak.", "See Page 4", "John Page came.")
    assert got.count("Schröder") == 1 and "Hans Schröder" in got and "Page" not in got


@pytest.mark.parametrize("line, value", [
    ("MRN: 904-82-1175", "904-82-1175"), ("MRN: ABC-123-001", "ABC-123-001"), ("The patient (MRN 904-82-1175) was seen.", "904-82-1175"),
    ("MRN #: 90-48-21", "90-48-21"), ("Medical Record #: 904-82-1175", "904-82-1175"), ("Chart #: 12-34-56", "12-34-56"),
    ("Dosya No: 12-34567", "12-34567"), ("Hasta No: 904-82-1175", "904-82-1175"), ("Passport No: U-12-345678", "U-12-345678"),
    ("SSN: 123-45-4821", "123-45-4821"), ("SSN 123-45-4821 was given", "123-45-4821"),
    ("Social Security Number: 123 45 4821", "123 45 4821"), ("National ID (Synthetic): XXX-XX-4821", "XXX-XX-4821"),
    ("T.C. Kimlik No: 123******45", "123******45"), ("Health Insurance No: AB-123-456", "AB-123-456")])
def test_personal_numbers_with_hyphens(line, value):
    assert _taped(line) == [value]


@pytest.mark.parametrize("line", [
    "Patient ID: 101-003", "Hasta No: 1001-0203", "Subject No: 905-043", "Protokol No: ABC-123-001", "Protocol #: ABC-123-001",
    "Dosya No: ABC-123-001", "Screening No: 904-82-1175", "SSN count 12 in 2024", "SSN: XXX-XX-XXXX", "MRN: N/A"])
def test_study_numbers_stay(line):
    assert _taped(line) == []
