# KVKK PDF Redactor

**Covers personal data in PDF files with black tape, removes what is underneath and then checks its own result.** Works on digital PDFs, on scans and on photos of a page. Made for Turkish hospital and clinical trial documents, in Turkish and English.

One Windows program with its own window. Nothing to install, no account, no internet connection: your documents never leave your computer.

![The program window](docs/window.png)

> **It is a helper, not a guarantee.** It can miss a name. Read every copy before you send it.

## Use

1. Download `KVKK-PDF-Redactor.exe` from [Releases](https://github.com/ardaguerel/kvkk-pdf-redactor/releases) and start it. Windows may warn about an unknown publisher because the program is not signed: **More info → Run anyway**.
2. Drop files onto the window, or click to choose them: PDF, JPG, PNG, HEIC (iPhone), AVIF, WebP, TIFF, BMP or GIF. Every document gets a **tab** of its own. The files are read in the background, one after the other, and you can already work on those that are ready.
3. Look at every page:

| Mark | Meaning | What you can do |
|---|---|---|
| Red | Will be taped | Click to leave it visible |
| Green, dashed | Stays visible, for example the name of a doctor or nurse | Click to tape it |
| Orange | A label, a name or handwriting that could not be read completely | Look there, draw a box if needed |
| Blue | A box you drew | Drag to draw, right-click to remove |

4. **Save taped copy.** The original is never changed. The copy goes into the same folder under the same name with a label: `report.pdf` becomes `report_redacted.pdf` (`report_karartılmış.pdf` if the window is in Turkish). If the check still finds something, the name also says `NOT-SAFE`.

If hardly a word on a page can be read, the program says so. Cover everything personal on that page yourself. If the folder is read-only, it asks for another one.

**Tabs:** close one with ×, the middle mouse button or `Ctrl+W`; go to the next with `Ctrl+Tab`. ✓ means that a copy was saved, ● that you changed boxes and have not saved yet. The program asks before such changes are lost.

**Dark or light:** the button at the top right. At the first start the program follows the setting of Windows. The page itself always stays white.

**Photos:** shadows, a dark table around the page and a tilt of up to 12 degrees are corrected before the page is read. What decides is the size of the letters: below about 8 dots a warning asks you to read the page word by word. For an A4 page this is a photo less than about 1,000 dots high. Send photos as a file, not as a messenger preview.

**Handwriting** is read by a second text reader. Like everything else it works on your computer, without a connection. It is good with clear handwriting and poor with hurried handwriting, so check every handwritten line yourself. Writing that it sees but cannot read, such as many signatures, gets an orange frame.

**Signatures, stamps and faces are not taped by themselves.** Draw a box over them.

## What it finds

| Data | How |
|---|---|
| Turkish ID number, IBAN | Checksum. In scans also numbers that look misread |
| Other ID numbers | Label next to them (`SSN`, `National ID`, `NHS Number`), also if a part is hidden: `XXX-XX-4821` |
| Phone, e-mail | Pattern |
| Name, relative's name, birth date, address, file and admission numbers | Label next to it or above it (`Hasta Adı Soyadı`, `Adı` and `Soyadı`, `Date of Birth` …) |
| The same person again | Followed through the whole file: surname alone, capitals, endings (`Yılmaz'ın`), small OCR errors |
| Lists of patients, such as a screening list | Every line below headings such as `Adı Soyadı`, `Doğum Tarihi`, `Telefon` |
| Names without a label | A first name from a list (Turkish, Kurdish and about 22,100 from other countries) plus a capitalised word; a capitalised word plus a typical Turkish surname (`Yılmaz`, `…oğlu`) or one of about 94,600 foreign surnames; Asian names with the family name in front (`Zhang Xiaoming`, `Kim Min-jun`, `Nguyen Van An`); historic and old-fashioned Turkish names (`Mimar Sinan`, `Şemseddin`); a name after `Sayın` / `Mr.`; after that also the surname alone, even if a doctor has the same surname. Names in Cyrillic, Greek, Arabic or Chinese script are **not** read |
| Lists of single names | Three or more in a column, side by side or after each other (`Ayşe, Mehmet and Luke`), when most of them are on the name lists. The unknown ones between them are taped too. A single first name anywhere else is not |
| Cards side by side, as in a staff directory | The line below repeated headings such as `First Name`, `Last Name` |
| Addresses without a label | At least two parts of an address together: `Mah.`, `Cad.`, `Sok.`, `Apt.`, `No:`, `Kat`, `Daire`, `Street`, `Road`, `…straße`, a postal code, a Turkish province. The whole address is taped, from the building or the district to the postal code, town and country |
| A name or an address that goes on in the next line | The end of one line and the start of the next are read together, also in justified text, in the cells of a table and with a hyphen (`Ke-` / `mal`) |
| Barcodes and QR codes | Image detection. They often contain the ID number |

**Stays visible:** study codes, subject and screening numbers, visit and lab dates, hospital and department names, and the names of doctors, nurses and coordinators when a title or role stands with them (`Uzm. Dr.`, `Hemşire`, `Study Coordinator`). If a patient has the same name as a nurse or coordinator, it is taped.

**Streets named after people:** in `Prof. Dr. Aziz Örnekçi Cad. No: 7` the name is part of the address, neither a doctor nor a patient. A street on its own (`Mustafa Kemal Caddesi`) is only marked; click it to tape it. The address of a hospital, a university or a company stays visible if its name stands before it or in the three lines above it. A line with a person's name in between, or words such as `ikamet` or `lives`, make it a home address again.

## Options

| Option | Default | |
|---|---|---|
| Tape hospital "Protokol No" | on | In hospital papers it is usually the patient's admission number. A value that looks like a study code (`ABC-123-001`) stays visible either way. Next to `MRN`, `Medical Record No`, `Passport No` or an insurance number everything is taped, however it is written. Next to `Hasta No` or `Patient ID` a number such as `101-003` stays visible, because study papers use these labels for the subject number. |
| Tape names without a label | on | |
| Tape addresses | on | Off: no address is taped, not even next to a label. They stay marked, so you can tape single ones with a click. |
| Tape barcodes and QR codes | on | |
| Save every page as an image | off | Strictest: no text remains in the file, but it can no longer be searched |
| Always keep / Also tape | empty | Your own lists. The keep list is remembered. The tape list is not, because it is personal data. |

## Speed

Several pages are read at the same time, one per processor core (up to six). A scanned page takes about 3.5 seconds of work to read and as long to write and check, because two text readers look at it. A digital page takes about half a second each. A photo with shadows takes longer. Each processor core in use needs up to 600 MB of memory.

## Why a black box alone is not enough

Drawing a box over text hides it on screen only. This program also handles:

- **Text under the tape:** deleted from the file. On scans the pixels are overwritten.
- **Hidden parts:** title and author, bookmarks, comments, attachments, form fields, links, switched-off layers, text outside the visible page, alternative texts, earlier saved versions. The copy starts as a new, empty file.
- **Scans with a text layer:** the layer can be shifted, so a search finds nothing while the number is still readable. The old layer is ignored and dropped.
- **The file name:** a name or number that is taped inside is also left out of the name of the copy. `Ayşe Yılmaz discharge.pdf` becomes `discharge_redacted.pdf`.

After saving, the finished file is opened again, every page is read by OCR like a stranger would, and anything still found is reported.

**What remains:** the length of a tape can hint at a name. Short names therefore get a wider tape where there is room.

## Measured on invented documents

200 generated documents of four kinds, made anew for version 0.5.1: discharge letters in Turkish and English, lab reports, consent pages. The rules were written with the same kinds of document, so your own will be harder. Every planted item was checked at its true position on the page.

| Input | Documents | Items covered |
|---|---|---|
| Digital PDF | 56 | 365 of 365 |
| Scan, 300 dpi | 32 | 208 of 208 |
| Scan, 200 dpi, tilted by up to 0.9 degrees | 80 | 523 of 523 |
| Poor scan, 150 dpi, tilted, noisy | 32 | 208 of 208 |
| Phone photo: shadow, tilt up to 6 degrees, dark table, slightly blurred, 1,100 to 4,000 dots high | 56 | 364 of 364, measured with version 0.5.0. Version 0.3.0, with one text reader, missed 4 of 364 in a similar set |

Of the study codes, subject numbers, dates and doctor names that should stay, 1,113 of 1,114 were still visible in the PDFs and scans. The other one was the surname of a doctor that a patient on the same page had too. Scan at 300 dpi if you can: a photo is always the weaker choice.

**Turkish and Kurdish names without a label** depend on the list of first names. It was extended in version 0.2.2 and tried on names from three sources that were not used to write it, one invented sentence for each name in a digital PDF:

| Names | Tried | Missed in 0.2.1 | Missed by the first draft of the new list |
|---|---|---|---|
| Popular names of 1950 to 2025 (newspaper article on the TÜİK figures) | 32 | 17 | 1 |
| Kurdish names (two name websites) | 165 | 162 | 96 |
| Rare Turkish names for girls (newspaper list) | 113 | 78 | 57 |

Most of the missed names were then added. **So common names are now found, but expect that a rare first name without a label is still missed.** In 10,761 ordinary Turkish sentences (Universal Dependencies treebanks BOUN and PUD), the longer list put about 215 more boxes on names; about ten more boxes were wrong. The surname rule adds about 40 more, one or two of them wrong. Names that are also everyday words, such as `Demir` or `Güven`, are taped only next to a label, `Sayın`, `Hanım` or `Bey`.

**Foreign names without a label** (measured for version 0.3.0): 149 names from many countries, four invented sentences for each: 556 of 596 were taped, before 132. The names were chosen by hand and some rules were improved with them, so expect somewhat less. The price is more boxes that nobody needs: in 20 public English study protocols (ClinicalTrials.gov) there are 109 instead of 59, most of them on authors in the literature lists or on criteria named after a person (McDonald).

**Asian names without a label** (version 0.5.0): 2,147 names of investigators in 23 Asian countries from a public trial register (ClinicalTrials.gov), kept apart when the lists were made, two invented sentences for each: 3,074 of 4,294 were taped completely (72%), with version 0.4.0 it was 2,106 (49%). **So about three of ten such names are still missed when no label stands next to them.** Type a name you know into *Also tape*.

The price is again more needless boxes: in the 20 English study protocols 185 names without a label are taped instead of 110, still mostly authors in the literature lists.

**Names in ordinary Turkish text:** of 3,491 mentions of people in sentences from the Turkish Wikipedia, 2,886 were taped (83%), before 2,741 (79%). A surname alone, such as `Atatürk`, is not taped if the full name does not stand in the same file.

**Names and addresses over the end of a line:** invented sentences and tables were set as real PDF pages in several widths, left-aligned, justified and centred. On pages that were not used to write the rules, 1,798 of 1,816 pieces of names and addresses were covered; in some of the others only the last `No:` of a line was partly visible. Version 0.4.0 covered 1,305 of the same pieces.

**Addresses without a label** were tried on 64 public postal addresses of Turkish medical chambers ([list of the Turkish Medical Association](https://ttb.org.tr/tabipodalari.php), read on 26 December 2026) that were not used to write the rules. The first draft found 46 completely, most of the text of 11 more, and little or nothing of 7. After that the rules were improved and find 63, so for other addresses expect something in between. In 20 public study protocols two streets, a road and the letterheads of the sponsors were found; hardly anything else was taken for an address.

**Handwriting** was tried on two stock photos with 24 first names: 23 were covered. One that lies partly under a pen and a watermark got an orange frame. That is far too little to promise anything about your forms.

Clean printed text with artificial noise and tilt; the photos are simulated too. **Real scans and photos with stamps, folds or fax quality will do worse.**

## Without the window

```
KVKK-PDF-Redactor.exe --auto file.pdf
```

Useful options: `--keep-protocol-no`, `--keep-addresses`, `--keep "Name"`, `--tape "Word"`, `--images`, `--password`. Exit code 0: check passed, 1: look at it, 2: could not be opened. In this mode an unreadable field or a page with very small letters also counts as a problem. You still have to read the result.

## Run or build it from source

Python 3.12 or later:

```
pip install -r requirements.txt
python redact.py
```

`build.bat` creates `KVKK-PDF-Redactor.exe` in `%LOCALAPPDATA%\KVKK-PDF-Redactor-build\dist` and opens that folder. It does not write into this folder, because a synced drive (Google Drive, OneDrive) can leave the file incomplete. Tests: `pip install pytest`, then `python -m pytest`. All test documents are generated and invented; `python tests/synthetic.py samples` writes some to try out.

## Legal note

A taped document is not automatically anonymous. Under KVKK (Law No. 6698, Art. 3) data is anonymous only if the person cannot be identified even by combining it with other data. Dates, a rare diagnosis or a small centre can be enough. This program is not legal advice.

## Türkçe özet

PDF dosyalarındaki kişisel verileri siyah bantla kapatan, altındaki metni dosyadan silen ve sonucu kendisi denetleyen bir Windows programı. Dijital ve taranmış belgelerle, ayrıca telefonla çekilmiş sayfa fotoğraflarıyla (JPG, PNG, HEIC, AVIF, WebP) çalışır. Kurulum gerektirmez, belgeler bilgisayarınızdan çıkmaz. Dosyaları pencereye sürükleyip bırakın, her belge ayrı bir sekmede açılır; açık ve koyu görünüm vardır; karartılmış kopya aynı klasöre, aynı adla ve "karartılmış" etiketiyle yazılır; dosya adında hasta adı varsa çıkarılır. T.C. kimlik numarası, ad soyad, doğum tarihi, telefon, adres, dosya numarası, barkod ve karekodları bulur; yabancı adları da tanır; çalışma kodları, gönüllü numaraları, vizit tarihleri, kurum ve bölüm adları ile hekim, hemşire ve koordinatör adları görünür kalır. Hastane "Protokol No" alanının karartılıp karartılmayacağını siz seçersiniz. Kutulara tıklayarak seçimi değiştirebilir, imza ve kaşeler için kendiniz kutu çizebilirsiniz. Okunaklı el yazısını, ad listelerini ve "Mah., Cad., Sok., No" gibi ipuçlarından etiketsiz adresleri de bulur; kişi adı taşıyan sokaklar hasta veya hekim sanılmaz, hastane ve şirket adresleri görünür kalır. Satır sonunda bölünen ad soyad ve adresleri bütün olarak kapatır; Asya kökenli ve tarihî Türk adlarını da tanır. El yazısı her zaman doğru okunmaz, bu satırları kendiniz kontrol edin. Program bir ad veya numarayı kaçırabilir: göndermeden önce kopyayı mutlaka okuyun. Arayüz Türkçe ve İngilizcedir.

## Author and licence

Arda GÜREL, clinical research specialist · [CV](https://ardaguerel.github.io/CV) · [LinkedIn](https://www.linkedin.com/in/ardagurel)

[AGPL-3.0](LICENSE), because the program is built on [PyMuPDF](https://github.com/pymupdf/PyMuPDF). Also included: Tesseract language files, two networks of [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) ([details](models/README.md)) and [zxing-cpp](https://github.com/zxing-cpp/zxing-cpp) (all Apache 2.0), [ONNX Runtime](https://github.com/microsoft/onnxruntime) (MIT), [Pillow](https://github.com/python-pillow/Pillow) (MIT-CMU), [pillow-heif](https://github.com/bigcat88/pillow_heif) (BSD-3-Clause) with libheif and libde265 (LGPL-3.0) and x265 (GPL-2.0), [TkinterDnD2](https://github.com/Eliav2/tkinterdnd2) and the [Sun Valley theme](https://github.com/rdbende/Sun-Valley-ttk-theme) (both MIT).

`assets/names.txt`: first names and surnames of many countries, as of 26 December 2026. Compiled from [Faker](https://github.com/joke2k/faker) 40.83.0 (MIT), the name lists of the 1990 census of the [US Census Bureau](https://www.census.gov/topics/population/genealogy/data/1990_census.html) (public domain), [popular names by country](https://github.com/sigpwned/popular-names-by-country-dataset) (CC0), single first names and surnames that at least two investigators in Asia share in the public register [ClinicalTrials.gov](https://clinicaltrials.gov), and lists written for this program. It holds single names only, no full name of anybody. Words that are also everyday words are kept apart.
