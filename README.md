# KVKK PDF Redactor

**Covers personal data in PDF files with black tape, removes what is underneath and then checks its own result.** Works on digital PDFs and on scans. Made for Turkish hospital and clinical trial documents, in Turkish and English.

One Windows program with its own window. Nothing to install, no account, no internet connection: your documents never leave your computer.

![The program window](docs/window.png)

> **It is a helper, not a guarantee.** It can miss a name. Read every copy before you send it.

## Use

1. Download `KVKK-PDF-Redactor.exe` from [Releases](https://github.com/ardaguerel/kvkk-pdf-redactor/releases) and start it. Windows may warn about an unknown publisher because the program is not signed: **More info → Run anyway**.
2. Drop a PDF onto the window, or click to choose one. Photos (JPG, PNG, TIFF) work too. If you drop several files, they wait in line.
3. Look at every page:

| Mark | Meaning | What you can do |
|---|---|---|
| Red | Will be taped | Click to leave it visible |
| Green, dashed | Stays visible, for example the name of a doctor or nurse | Click to tape it |
| Orange | A label or name that could not be read completely | Look there, draw a box if needed |
| Blue | A box you drew | Drag to draw, right-click to remove |

4. **Save taped copy.** The original is never changed. The copy goes into the same folder under the same name with a label: `report.pdf` becomes `report_redacted.pdf` (`report_karartılmış.pdf` if the window is in Turkish). If the check still finds something, the name also says `NOT-SAFE`.

**Signatures, handwriting, stamps and photos are not recognised.** Draw a box over them.

## What it finds

| Data | How |
|---|---|
| Turkish ID number, IBAN | Checksum. In scans also numbers that look misread |
| Phone, e-mail | Pattern |
| Name, relative's name, birth date, address, file and admission numbers | Label next to it or above it (`Hasta Adı Soyadı`, `Date of Birth` …) |
| The same person again | Followed through the whole file: surname alone, capitals, endings (`Yılmaz'ın`), small OCR errors |
| Names without a label | A common first name plus a capitalised word, or a name after `Sayın` / `Mr.` |
| Barcodes and QR codes | Image detection. They often contain the ID number |

**Stays visible:** study codes, subject and screening numbers, visit and lab dates, hospital and department names, and the names of doctors, nurses and coordinators when a title or role stands with them (`Uzm. Dr.`, `Hemşire`, `Study Coordinator`). If a patient has the same name as a nurse or coordinator, it is taped.

## Options

| Option | Default | |
|---|---|---|
| Tape hospital "Protokol No" | on | In hospital papers it is usually the patient's admission number. A value that looks like a study code (`ABC-123-001`) stays visible either way. |
| Tape names without a label | on | |
| Tape barcodes and QR codes | on | |
| Save every page as an image | off | Strictest: no text remains in the file, but it can no longer be searched |
| Always keep / Also tape | empty | Your own lists. The keep list is remembered. The tape list is not, because it is personal data. |

## Speed

Several pages are read at the same time, one per processor core (up to six). A scanned page takes about 1.3 seconds of work to read and 1.5 seconds to write and check, a digital page about a third of that.

## Why a black box alone is not enough

Drawing a box over text hides it on screen only. This program also handles:

- **Text under the tape:** deleted from the file. On scans the pixels are overwritten.
- **Hidden parts:** title and author, bookmarks, comments, attachments, form fields, links, switched-off layers, text outside the visible page, alternative texts, earlier saved versions. The copy starts as a new, empty file.
- **Scans with a text layer:** the layer can be shifted, so a search finds nothing while the number is still readable. The old layer is ignored and dropped.
- **The file name:** a name or number that is taped inside is also left out of the name of the copy. `Ayşe Yılmaz discharge.pdf` becomes `discharge_redacted.pdf`.

After saving, the finished file is opened again, every page is read by OCR like a stranger would, and anything still found is reported.

**What remains:** the length of a tape can hint at a name. Short names therefore get a wider tape where there is room.

## Measured on invented documents

184 generated documents that were not used while the rules were written: discharge letters, lab reports, consent pages. Every planted item was checked at its true position on the page.

| Input | Documents | Items covered | Missed without a warning |
|---|---|---|---|
| Digital PDF | 40 | 260 of 260 | 0 |
| Scan, 300 dpi | 24 | 156 of 156 | 0 |
| Scan, 200 dpi, tilted | 80 | 520 of 520 | 0 |
| Poor scan, 150 dpi, tilted, noisy | 40 | 257 of 260 | 0, because every page below 180 dpi raises a warning |

Of the study codes, subject numbers, dates and doctor names that should stay, all 1 049 were still visible. Scan at 300 dpi if you can.

Clean printed text with artificial noise and tilt. **Real scans with stamps, folds or fax quality will do worse.**

## Without the window

```
KVKK-PDF-Redactor.exe --auto file.pdf
```

Useful options: `--keep-protocol-no`, `--keep "Name"`, `--tape "Word"`, `--images`, `--password`. Exit code 0: check passed, 1: look at it, 2: could not be opened. In this mode an unreadable field or a scan below 180 dpi also counts as a problem. You still have to read the result.

## Run or build it from source

Python 3.12 or later:

```
pip install -r requirements.txt
python redact.py
```

`build.bat` creates `dist\KVKK-PDF-Redactor.exe`. Tests: `pip install pytest`, then `python -m pytest`. All test documents are generated and invented; `python tests/synthetic.py samples` writes some to try out.

## Legal note

A taped document is not automatically anonymous. Under KVKK (Law No. 6698, Art. 3) data is anonymous only if the person cannot be identified even by combining it with other data. Dates, a rare diagnosis or a small centre can be enough. This program is not legal advice.

## Türkçe özet

PDF dosyalarındaki kişisel verileri siyah bantla kapatan, altındaki metni dosyadan silen ve sonucu kendisi denetleyen bir Windows programı. Hem dijital hem taranmış belgelerle çalışır. Kurulum gerektirmez, belgeler bilgisayarınızdan çıkmaz. Dosyaları pencereye sürükleyip bırakın; karartılmış kopya aynı klasöre, aynı adla ve "karartılmış" etiketiyle yazılır; dosya adında hasta adı varsa çıkarılır. T.C. kimlik numarası, ad soyad, doğum tarihi, telefon, adres, dosya numarası, barkod ve karekodları bulur; çalışma kodları, gönüllü numaraları, vizit tarihleri, kurum ve bölüm adları ile hekim, hemşire ve koordinatör adları görünür kalır. Hastane "Protokol No" alanının karartılıp karartılmayacağını siz seçersiniz. Kutulara tıklayarak seçimi değiştirebilir, imza, el yazısı ve kaşeler için kendiniz kutu çizebilirsiniz. Program bir ad veya numarayı kaçırabilir: göndermeden önce kopyayı mutlaka okuyun. Arayüz Türkçe ve İngilizcedir.

## Author and licence

Arda GÜREL, clinical research specialist · [CV](https://ardaguerel.github.io/CV) · [LinkedIn](https://www.linkedin.com/in/ardagurel)

[AGPL-3.0](LICENSE), because the program is built on [PyMuPDF](https://github.com/pymupdf/PyMuPDF). Also included: Tesseract language files and [zxing-cpp](https://github.com/zxing-cpp/zxing-cpp) (both Apache 2.0), [TkinterDnD2](https://github.com/Eliav2/tkinterdnd2) and the [Sun Valley theme](https://github.com/rdbende/Sun-Valley-ttk-theme) (both MIT).
