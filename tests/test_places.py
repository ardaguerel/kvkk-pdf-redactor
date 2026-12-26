"""Addresses, streets named after people, lists of single names. Everything is invented."""
import pytest

from redactor import rules as R
from redactor.detect import Detector, Options
from redactor.pages import Word, _rows


def find(text, **options):
    """Hits in some lines of text; two blanks or more start a new column."""
    lines = []
    for n, line in enumerate(text.split("\n")):
        x, words = 50, []
        for w in line.split(" "):
            if w:
                words.append(Word(w, [(x + 5 * i, 100 + 14 * n, x + 5 * i + 5, 110 + 14 * n) for i in range(len(w))], False))
            x += 5 * len(w) + 4 if w else 20
        lines.append((words, True))
    return Detector(Options(**options)).run([_rows(0, lines)])


def taped(text, **options):
    return [h.text for h in find(text, **options) if h.tape]


@pytest.mark.parametrize("before, address, after", [
    ("Hasta", "Caferağa Mah. Moda Cad. No: 5/3 34710 Kadıköy / İstanbul", "adresinde yaşıyor."),
    ("", "Atatürk Mahallesi 1453. Sokak No:12 Daire:4 Çankaya/Ankara", ""),
    ("", "Yunus Emre Mah. Şehit Mehmet Yılmaz Sok. No: 3/A Melikgazi / KAYSERİ", ""),
    ("", "Barbaros Mah. Ihlamur Apt. No: 6 Kat 2 Diyarbakır", ""),
    ("", "MERKEZ MAH. ÖRNEK HANIM CAD. DENEME İŞ MERKEZİ NO:63/11, MERKEZ / KARS", ""),
    ("", "ÖRNEK MAH. 3.CAD. ÜZERİ DENEME İŞHANI C BLOK DAİ:4 PARK KARŞISI / SAKARYA", ""),
    ("", "caferağa mah. moda cad. no:5 kadıköy", ""),
    ("She lives at", "12 Martin Luther King Drive, Springfield, IL 62701", "with her son."),
    ("", "45 Elm Street, Apt 4B, Boston, MA 02108", ""),
    ("", "Königstraße 12, 70173 Stuttgart", ""),
    ("", "12 rue de la Paix, 75002 Paris", "")])
def test_address_without_a_label(before, address, after):
    assert taped(f"{before} {address} {after}".strip()) == [address]


def test_address_of_several_lines():
    assert taped("Ayşe Deneme\nGüneş Sitesi A Blok D: 12\n06500 Çankaya/Ankara") == \
        ["Ayşe Deneme", "Güneş Sitesi A Blok D: 12", "06500 Çankaya/Ankara"]
    assert taped("Hasta Moda Cad. No: 7/3 Melikgazi /\nKayseri adresinde yaşıyor.") == ["Moda Cad. No: 7/3 Melikgazi /", "Kayseri"]
    assert taped("John Smith\n221B Baker Street\nLondon NW1 6XE") == ["John Smith", "221B Baker Street", "London NW1 6XE"]


def test_street_named_after_a_person():
    for text in ("Mustafa Kemal Caddesi üzerinde düştü.", "George Washington Avenue was closed.", "Bağdat Caddesi'nde yürürken ağrısı oldu."):
        hits = find(text)
        assert [(h.kind, h.tape) for h in hits] == [(R.ADDRESS, False)], text


def test_doctor_in_a_street_name_is_no_doctor():
    """Otherwise a patient with the same name would stay visible."""
    text = "Hasta Aziz Örnekçi 45 yaşında.\nProf. Dr. Aziz Örnekçi Cad. No: 7 Yenimahalle Ankara"
    assert taped(text) == ["Aziz Örnekçi", "Prof. Dr. Aziz Örnekçi Cad. No: 7 Yenimahalle Ankara"]


def test_patient_with_the_name_of_a_street():
    text = "Adı Soyadı: Mustafa Kemal Deneme\nMustafa Kemal Bulvarı No: 14 Çankaya/Ankara"
    assert taped(text) == ["Mustafa Kemal Deneme", "Mustafa Kemal Bulvarı No: 14 Çankaya/Ankara"]
    assert taped(text, addresses=False) == ["Mustafa Kemal Deneme"]


def test_name_in_front_of_an_address():
    assert taped("Mary Example, 45 Elm Street, Boston, MA 02108")[0] == "Mary Example"
    assert taped("Fatma Deneme Cumhuriyet Mah. Gül Sok. No: 4 Kayseri", addresses=False) == ["Fatma Deneme"]


@pytest.mark.parametrize("text", [
    "Deneme Hastanesi\nMustafa Kemal Bulvarı No: 14 Çankaya/Ankara", "Deneme İlaç A.Ş. Büyükdere Cad. No: 100 Şişli İstanbul",
    "Kurum Adresi: Büyükdere Cad. No: 100 Şişli İstanbul", "Site Address: 100 Hospital Road, Boston"])
def test_address_of_an_institution_stays(text):
    assert taped(text) == []
    assert any(h.kind == R.ADDRESS and h.why == "address of an institution" for h in find(text))


def test_home_address_below_a_hospital():
    assert taped("Deneme Hastanesi\nAyşe Deneme\nModa Cad. No: 5 Kadıköy")[-1] == "Moda Cad. No: 5 Kadıköy"
    assert taped("Deneme Hastanesi, ikamet: Moda Cad. No: 5 Kadıköy") == ["Moda Cad. No: 5 Kadıköy"]
    assert taped("Adres: Deneme Hastanesi karşısı") == ["Deneme Hastanesi karşısı"]


@pytest.mark.parametrize("text", [
    "Severe CAD. No 5 vessel disease", "Kardiyojenik Şok No: 3", "AV Blok 2. derece, sol dal bloku Kat 3 artmış", "CD4 200, CD 8 100, SK 5 mg",
    "Visit 3 Unit 5 Protocol No: 12 Istanbul Turkey", "Table 2 Chi Square Test 4", "Şiddetli Ağrı 12345 Mide Bulantısı",
    "Vizit 2 İstanbul merkezinde yapıldı. 3. kat poliklinik", "Hava Yolu 3. gün açık", "Site 12, Floor plan 3"])
def test_no_address(text):
    assert [h.text for h in find(text) if h.kind == R.ADDRESS] == []


def test_names_on_their_own_in_a_list():
    assert taped("Luke\nMadison\nBen\nCherntka\nEvelyn") == ["Luke", "Madison", "Ben", "Cherntka", "Evelyn"]
    assert sorted(taped("1. Ayşe  1. Mehmet\n2. Elif  2. Hasan\n3. Zeynep  3. Burak")) == \
        ["Ayşe", "Burak", "Elif", "Hasan", "Mehmet", "Zeynep"]
    assert "Deneme Örnek" in taped("Luke\nMadison\nBen\n  WORD\nDeneme Örnek\nEvelyn")      # a stray word beside the column
    assert taped("Toplantıya Ayşe, Mehmet ve Berfin geldi.") == ["Ayşe", "Mehmet", "Berfin"]


@pytest.mark.parametrize("text", [
    "Glukoz\nSodyum\nPotasyum\nKalsiyum\nKreatinin", "Ocak\nŞubat\nMart\nNisan\nMayıs", "April\nMay\nJune\nAugust",
    "Kardiyoloji\nOnkoloji\nNöroloji\nRadyoloji", "Ankara\nİstanbul\nAntalya\nKayseri\nDiyarbakır", "Paris, London, Berlin and Sydney",
    "Tarih  Vizit  Sonuç  Birim\nHafif  Orta  Ağır  Şiddetli", "Demir\nSabit\nGüven\nIşık"])
def test_lists_of_other_things(text):
    assert taped(text) == []


def test_cards_side_by_side():
    text = ("First Name    First Name    First Name    Edit view\nHannah        April         Clinton\n"
            "Last Name     Last Name     Last Name\nBooth         Larson        Daniels       Add fields\n"
            "Title         Title         Title\nManager       Assistant     Engineer")
    assert taped(text) == ["Hannah", "April", "Clinton", "Booth", "Larson", "Daniels"]
