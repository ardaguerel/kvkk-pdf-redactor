"""End to end: writes a file, reads the result back and looks for what must be gone."""
import os

import numpy as np
import pymupdf
import pytest

from redactor import rules as R
from redactor.core import Job, NeedPassword, NoAccess
from redactor.detect import Options
from redactor.pool import Processes
from synthetic import Maker, darkness, on_scan, places, scan


def run(tmp_path, data, options=None, name="input.pdf", before_save=None, **save):
    path = tmp_path / name
    path.write_bytes(data)
    job = Job(str(path))
    job.read()
    job.find(options)
    if before_save:
        before_save(job)
    result = job.save(**save)
    assert path.read_bytes() == data               # the original is never changed
    with open(result.path, "rb") as f:            # not opened as a file: Windows would lock it
        return job, result, pymupdf.open("pdf", f.read())


def everything(doc):
    """All text and all raw content of a file, folded."""
    parts = [str(doc.metadata), str(doc.get_toc()), doc.get_xml_metadata()]
    for p in doc:
        parts.append(p.get_text(flags=pymupdf.TEXTFLAGS_TEXT & ~pymupdf.TEXT_MEDIABOX_CLIP))
        parts += [str(a.info) for a in p.annots()]
    for x in range(1, doc.xref_length()):
        parts.append(doc.xref_object(x))
        if doc.xref_is_stream(x):
            b = doc.xref_stream(x) or b""
            parts += [b.decode("latin-1"), b.decode("utf-16-be", "ignore"), b[1:].decode("utf-16-be", "ignore")]
    return R.fold(" ".join(parts))


@pytest.mark.parametrize("seed", range(6))
def test_digital(tmp_path, seed):
    for s in Maker(seed).all():
        job, r, doc = run(tmp_path, s.pdf, name=f"{s.kind}.pdf")
        assert r.ok, r.left
        raw = everything(doc)
        for what, value in s.secret.items():
            assert R.fold(value) not in raw, (s.kind, what)
        for what, rect, must in places(s):
            if must:
                assert darkness(doc[0], on_scan(rect, doc[0].rect, 0)) > 0.93, (s.kind, what)
        text = " ".join(doc[0].get_text().split())
        assert all(word in text for k in s.keep for word in k.split() if word != Maker(seed).last)


@pytest.mark.parametrize("seed", range(2))
def test_scan(tmp_path, seed):
    for s in Maker(seed).all():
        job, r, doc = run(tmp_path, scan(s.pdf, seed=seed), name=f"{s.kind}.pdf")
        assert job.info[0].scanned and not doc[0].get_text().strip()
        for what, rect, must in places(s):
            d = darkness(doc[0], on_scan(rect, doc[0].rect, 0.7))
            assert (d > 0.93) if must else (d < 0.35), (s.kind, what, d)


def test_misaligned_text_layer(tmp_path):
    """Search says the number is gone, but the picture still shows it. This must not happen."""
    s = Maker(3).letter()
    job, r, doc = run(tmp_path, scan(s.pdf, angle=0, text_layer=14))
    for what, rect, must in places(s):
        if must:
            assert darkness(doc[0], on_scan(rect, doc[0].rect, 0)) > 0.93, what


def test_hidden_places(tmp_path):
    m = Maker(4)
    doc = pymupdf.open("pdf", m.letter().pdf)
    p = doc[0]
    doc.set_metadata({"title": f"Epikriz {m.name}", "author": m.name})
    doc.set_toc([[1, m.name, 1]])
    p.add_text_annot((300, 400), f"Not: {m.name}")
    doc.embfile_add("a.txt", m.name.encode())
    p.insert_text((60, 900), f"Hasta Adi: {m.name} {m.id}", fontsize=9)            # below the visible page
    p.insert_text((60, 500), f"TCKN {m.id}", fontsize=9, render_mode=3)            # invisible
    layer = doc.add_ocg("hidden", on=False)
    p.insert_text((60, 520), f"TCKN {m.id}", fontsize=9, oc=layer)                 # layer switched off
    w = pymupdf.Widget()
    w.field_name, w.field_type, w.rect = "f", pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(60, 540, 300, 556)
    w.field_value = m.id
    p.add_widget(w)
    job, r, out = run(tmp_path, doc.tobytes())
    assert {"properties", "bookmarks", "attachments", "comments", "form fields", "layers"} <= set(job.notes)
    assert r.ok, r.left
    raw = everything(out)
    for x in (m.id, R.fold(m.name), R.fold(m.first)):
        assert x not in raw
    assert not Job._hidden(out)


def test_alternative_text(tmp_path):
    """Text for screen readers inside the page content must go too, and must not hide the visible text."""
    m = Maker(5)
    doc = pymupdf.open("pdf", m.english().pdf)
    p = doc[0]
    raw = p.read_contents()
    secret = ("\ufeff" + m.name).encode("utf-16-be").hex().upper().encode()
    doc.update_stream(p.get_contents()[0], b"/Span <</ActualText <" + secret + b">>> BDC\n" + raw + b"\nEMC\n") \
        if len(p.get_contents()) == 1 else pytest.skip("several content streams")
    job, r, out = run(tmp_path, doc.tobytes())
    assert r.ok and secret.decode() not in everything(out) and R.fold(m.name) not in everything(out)


@pytest.mark.parametrize("angle", [90, 180, 270])
def test_rotated_page(tmp_path, angle):
    s = Maker(6).letter()
    doc = pymupdf.open("pdf", s.pdf)
    doc[0].set_rotation(angle)
    job, r, out = run(tmp_path, doc.tobytes())
    assert r.ok, r.left
    assert all(R.fold(v) not in everything(out) for v in s.secret.values())
    assert "ABC-123-001" in out[0].get_text()


def test_scan_on_its_side(tmp_path):
    s = Maker(1).letter()
    src = pymupdf.open("pdf", scan(s.pdf, dpi=200, angle=0))
    pix = src[0].get_pixmap(matrix=pymupdf.Matrix(200 / 72, 200 / 72).prerotate(90))
    doc = pymupdf.open()
    doc.new_page(width=842, height=595).insert_image((0, 0, 842, 595), pixmap=pix)
    job, r, out = run(tmp_path, doc.tobytes())
    assert job.info[0].turn and out[0].rect.height > out[0].rect.width
    for what, rect, must in places(s):
        if must:
            assert darkness(out[0], on_scan(rect, out[0].rect, 0)) > 0.93, what


def test_protocol_option(tmp_path):
    m = Maker(7)
    job, r, out = run(tmp_path, m.letter().pdf, Options(protocol_no=False))
    text = out[0].get_text()
    assert r.ok and m.admission in text and m.record not in text and m.study in text
    job, r, out = run(tmp_path, m.letter().pdf, Options(protocol_no=True))
    text = out[0].get_text()
    assert m.admission not in text and m.study in text and m.subject in text


def test_keep_and_tape_lists(tmp_path):
    m = Maker(8)
    job, r, out = run(tmp_path, m.consent().pdf, Options(keep=["Nurten Deneme"], tape=["araştırmaya"]))
    text = out[0].get_text()
    assert "Nurten Deneme" in text and "araştırmaya" not in text and m.name not in text


def test_doctor_with_the_same_surname(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_htmlbox((50, 50, 550, 700), "<p>Hasta Adı Soyadı: Ayşe Yılmaz</p><p>Hastayı Uzm. Dr. Kerem "
                                  "Yılmaz gördü. Yılmaz'ın şikayeti yok. AYŞE YILMAZ taburcu edildi. "
                                  "Yılmaz, Ayşe tekrar gelecek.</p><p>Fatma Demirtaş refakat etti.</p>")
    job, r, out = run(tmp_path, doc.tobytes())
    text = " ".join(out[0].get_text().split())
    assert r.ok and "Dr. Kerem Yılmaz gördü" in text
    assert text.count("Yılmaz") == 1 and "Ayşe" not in text and "AYŞE" not in text and "Demirtaş" not in text


def test_name_that_wraps_in_a_cell(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_htmlbox((50, 50, 420, 700), "<table><tr><td style='width:110px'>Hasta Adı Soyadı</td><td "
                                  "style='width:60px'>: Zübeyde Uğurlu</td><td>Cinsiyet</td><td>: Kadın</td></tr></table>"
                                  "<table><tr><td style='width:120px'>Adı Soyadı: Emine Büyükçelebi</td>"
                                  "<td style='width:130px'>İsteyen Doktor: Doç. Dr. Kerem Uğurlu</td></tr></table>",
                                  css="* {font-family: sans-serif; font-size: 11px}")
    job, r, out = run(tmp_path, doc.tobytes())
    text = " ".join(out[0].get_text().split())
    assert r.ok and "Zübeyde" not in text and "Emine" not in text and "Büyükçelebi" not in text
    assert text.count("Uğurlu") == 1 and "Kadın" in text


def test_drawn_box_over_a_vector_signature(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    p.insert_text((60, 60), "Imza")
    p.draw_bezier((100, 200), (150, 100), (200, 300), (260, 200), color=(0, 0, 1), width=2)
    box = pymupdf.Rect(90, 140, 270, 260)
    job, r, out = run(tmp_path, doc.tobytes(), before_save=lambda j: j.add_box(0, box))
    assert r.images == 1 and not out[0].get_drawings()
    assert np.frombuffer(out[0].get_pixmap(clip=box + (2, 2, -2, -2)).samples, np.uint8).max() < 40


def test_switching_a_hit_off_is_respected(tmp_path):
    m = Maker(9)

    def off(job):
        for h in job.hits:
            if h.kind == R.RECORD:
                h.tape, h.changed = False, True
        job.find(job.options)                      # survives a change of the options

    job, r, out = run(tmp_path, m.letter().pdf, before_save=off)
    assert r.ok and m.record in out[0].get_text()


def test_missed_item_is_reported(tmp_path):
    """The check has to notice when the tape does not cover everything."""
    m = Maker(10)

    def sabotage(job):
        job.hits = [h for h in job.hits if h.kind != R.ID]

    job, r, out = run(tmp_path, m.letter().pdf, before_save=sabotage)
    assert not r.ok and r.path.endswith("_NOT-SAFE.pdf") and any(k == R.ID for _, k, _ in r.left)
    assert m.id not in str(r.left)                 # the report itself is masked


def test_unreadable_field_is_reported(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_htmlbox((50, 50, 550, 700), "<p>EPİKRİZ RAPORU ÖRNEK SAYFA</p><p>Hastanın genel durumu iyi, "
                                  "kontrol önerildi, ilaçları düzenlendi.</p><p>T.C. Kimlik No:</p><p>Doğum Tarihi:</p>")
    job, r, out = run(tmp_path, scan(doc.tobytes(), angle=0), strict=True)
    assert not r.ok and {k for _, k, _ in job.empty} == {R.ID, R.BIRTH}


def test_images_only(tmp_path):
    job, r, out = run(tmp_path, Maker(11).consent().pdf, flatten=True)
    assert r.images == 1 and not out[0].get_text().strip()


def test_photo_as_input(tmp_path):
    m = Maker(12)
    page = pymupdf.open("pdf", m.letter().pdf)[0]
    job, r, out = run(tmp_path, page.get_pixmap(dpi=200).tobytes("png"), name="foto.png")
    assert r.path.endswith("foto_redacted.pdf") and any(h.kind == R.ID and h.tape for h in job.hits)


def test_file_name(tmp_path):
    """Same folder, same name plus the label."""
    job, r, out = run(tmp_path, Maker(13).letter().pdf, name="Epikriz (3) v2.1.pdf", label="karartılmış")
    assert r.path == str(tmp_path / "Epikriz (3) v2.1_karartılmış.pdf") and not job.stem()[1]
    assert not [f for f in os.listdir(tmp_path) if f.endswith(".tmp")]


def test_patient_is_left_out_of_the_file_name(tmp_path):
    m = Maker(13)
    path = tmp_path / "x.pdf"
    path.write_bytes(m.letter().pdf)
    job = Job(str(path))
    job.read()
    job.find()
    both = f"{m.first} {m.last}"
    for name, stem in ((f"{both} epikriz.v2", "epikriz.v2"), (f"Epikriz_{both.upper()}_2026-11", "Epikriz_2026-11"),
                       (f"{m.first}{m.last}-lab", "lab"), (f"{both}'ın raporu", "raporu"), (f"epikriz ({both})", "epikriz"),
                       (f"{m.id}_vizit 3", "vizit 3"), (f"HN{m.record} rapor", "HN rapor"), (both, ""),
                       (f"Dr {job_doctor(m)} rapor", f"Dr {job_doctor(m)} rapor")):
        job.path = str(tmp_path / f"{name}.pdf")
        assert job.stem() == (stem, stem != name), name
        assert job.target()[0] == str(tmp_path / f"{stem or 'document'}_redacted.pdf")


def job_doctor(m):
    return m.doctor.split()[0]


def test_copies_of_two_patients_do_not_overwrite_each_other(tmp_path):
    paths = []
    for seed in (13, 14):
        m = Maker(seed)
        job, r, out = run(tmp_path, m.letter().pdf, name=f"{m.first} {m.last} epikriz.pdf")
        paths.append(os.path.basename(r.path))
        assert job.save().path == r.path               # saving again replaces the own copy
    assert paths == ["epikriz_redacted.pdf", "epikriz 2_redacted.pdf"]


def test_result_follows_the_last_check(tmp_path):
    """After a failed check is repaired, only the good copy is left. Files of others are not deleted."""
    m = Maker(10)
    other = tmp_path / "input_redacted_NOT-SAFE.pdf"

    def sabotage(job):
        job.hits = [h for h in job.hits if h.kind != R.ID]

    job, r, out = run(tmp_path, m.letter().pdf, before_save=sabotage)
    assert r.path == str(other)
    job.find(job.options)
    assert job.save().ok and not other.exists()
    other.write_bytes(b"x")
    job, r, out = run(tmp_path, m.letter().pdf)
    assert r.ok and other.exists()


def test_several_processes_give_the_same_result(tmp_path):
    doc = pymupdf.open()
    for i in range(3):
        doc.insert_pdf(pymupdf.open("pdf", Maker(i).letter().pdf))
    doc.insert_pdf(pymupdf.open("pdf", scan(Maker(3).lab().pdf)))
    path = tmp_path / "x.pdf"
    path.write_bytes(doc.tobytes())
    pool, found = Processes(2), []
    try:
        for p in (None, pool):
            job = Job(str(path), pool=p)
            steps = []
            assert job.read(lambda n, total: steps.append(n) or True) and steps == list(range(5))
            job.find()
            r = job.save()
            assert r.ok, r.left
            found.append(([(h.page, h.kind, h.text, h.tape) for h in job.hits],
                          [page.get_text() for page in pymupdf.open("pdf", open(r.path, "rb").read())]))
        assert found[0] == found[1] and len(found[0][1]) == 4
        assert Job(str(path), pool=pool).read(lambda n, total: n < 1) is False      # cancelled
    finally:
        pool.close()


def test_password(tmp_path):
    data = pymupdf.open("pdf", Maker(14).letter().pdf).tobytes(encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="x",
                                                              owner_pw="y")
    path = tmp_path / "p.pdf"
    path.write_bytes(data)
    with pytest.raises(NeedPassword):
        Job(str(path))
    assert len(Job(str(path), "x")) == 1


def test_nurses_and_coordinators_stay_visible(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_htmlbox((50, 50, 550, 780), """<p>Örnek Hastanesi, Tıbbi Onkoloji Kliniği</p>
        <p>Hasta Adı Soyadı: Emine Büyükçelebi</p>
        <p>Araştırma Hemşiresi: Nurten Kurmaca</p><p>Saha Koordinatörü Burak Deneme aradı.</p>
        <p>Kan örneğini Hemşire Sevgi Örnekoğlu aldı. Nurten Hanım kontrol etti.</p>
        <p>Formu Tuğba Yazılı, Araştırma Koordinatörü, doldurdu. Sonra Burak Deneme imzaladı.</p>
        <p>Study Coordinator: Melis Uydurma</p>
        <p>Selma Hayali<br>Çalışma Hemşiresi</p>
        <p>Eğitim Hemşiresi Emine Büyükçelebi ile görüştü. Fatma Demirtaş refakat etti.</p>""",
        css="* {font-family: sans-serif; font-size: 11px}")
    for data in (doc.tobytes(), scan(doc.tobytes(), dpi=300, angle=0.3, noise=6, quality=85)):
        job, r, out = run(tmp_path, data)
        assert r.ok, r.left
        shown = " ".join(h.text for h in job.hits if not h.tape)
        taped = " ".join(h.text for h in job.hits if h.tape)
        for name in ("Nurten Kurmaca", "Burak Deneme", "Sevgi", "Tuğba", "Melis Uydurma", "Selma Hayali"):
            assert name in shown and name.split()[0] not in taped, name
        assert taped.count("Emine") == 2 and "Demirtaş" in taped and "Onkoloji" not in taped
    text = " ".join(run(tmp_path, doc.tobytes())[2][0].get_text().split())
    assert "Örnek Hastanesi, Tıbbi Onkoloji Kliniği" in text and "Emine" not in text and "Nurten Hanım" in text


def test_patient_and_witness_who_are_nurses(tmp_path):
    doc = pymupdf.open()
    doc.new_page().insert_htmlbox((50, 50, 550, 700), """<p>Hasta Adı Soyadı: Ayşe Yılmaz, Hemşire</p>
        <p>Hemşire Ayşe Yılmaz yatırıldı.</p><p>Tanık Adı Soyadı: Hemşire Selma Hayali</p>""")
    job, r, out = run(tmp_path, doc.tobytes())
    text = out[0].get_text()
    assert r.ok and "Ayşe" not in text and "Yılmaz" not in text and "Selma" not in text


def test_low_resolution_is_reported(tmp_path):
    """What counts is how many dots a letter has, not the number of dots per inch that the file claims."""
    data = Maker(1).english().pdf
    job, r, out = run(tmp_path, scan(data, dpi=60), strict=True)
    assert job.info[0].coarse and not r.ok
    job, r, out = run(tmp_path, scan(data, dpi=150), strict=True)
    assert not job.info[0].coarse and r.ok, r.left


def test_phone_photo_with_a_wrong_size(tmp_path):
    """A photo of 3000 points is more than a metre wide. Letters of that size were not read, and the check passed."""
    s = Maker(12).letter()
    pix = pymupdf.open("pdf", s.pdf)[0].get_pixmap(matrix=pymupdf.Matrix(5, 5))
    pix.set_dpi(72, 72)
    job, r, out = run(tmp_path, pix.tobytes("jpeg"), name="foto.jpg")
    assert max(out[0].rect.width, out[0].rect.height) <= 1300 and not job.info[0].coarse
    for what, rect, must in places(s):
        if must:
            k = out[0].rect.width / 595
            corners = on_scan(rect, pymupdf.Rect(0, 0, 595, 842), 0)
            assert darkness(out[0], [c * k for c in corners]) > 0.93, what


def test_page_that_cannot_be_read_is_reported(tmp_path):
    doc = pymupdf.open()
    p = doc.new_page()
    for k in range(20):                            # something like handwriting
        p.draw_polyline([(80 + i * 9, 100 + k * 28 + (i * i * (k + 3)) % 15) for i in range(40)], width=1.5)
    job, r, out = run(tmp_path, p.get_pixmap(dpi=200).tobytes("png"), name="el.png", strict=True)
    assert job.info[0].unread and not r.ok
    doc = pymupdf.open()
    doc.new_page()
    job, r, out = run(tmp_path, doc.tobytes(), name="leer.pdf", strict=True)
    assert r.ok


def test_folder_without_access(tmp_path):
    path = tmp_path / "a.pdf"
    path.write_bytes(Maker(1).english().pdf)
    job = Job(str(path))
    job.read()
    job.find()
    job.folder = str(tmp_path / "missing")
    with pytest.raises(NoAccess):
        job.save()
    job.folder = str(tmp_path)
    assert job.save().ok
