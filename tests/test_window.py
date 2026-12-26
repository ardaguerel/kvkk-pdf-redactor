"""The window itself: tabs, dark mode, work in the background. Needs a screen."""
import time
import tkinter as tk
from tkinter import messagebox

import pytest

from redactor import window
from redactor.tabs import FAILED, READING, READY
from synthetic import Maker


@pytest.fixture
def make(tmp_path, monkeypatch):
    monkeypatch.setattr(window, "settings_file", lambda: str(tmp_path / "settings.json"))
    asked, answer = [], [True]
    for name in ("askokcancel", "askyesno", "askretrycancel", "showwarning", "showerror"):
        monkeypatch.setattr(messagebox, name, lambda *a, _n=name, **k: (asked.append(_n), answer[0])[1])
    try:
        w = window.Window()
    except tk.TclError as e:
        pytest.skip(str(e))
    w.asked, w.answer, w.errors = asked, answer, []
    w.report_callback_exception = lambda *a: w.errors.append(a)

    def until(true, most=60):
        end = time.time() + most
        while not true():
            w.update()
            time.sleep(0.01)
            assert not w.errors, w.errors
            assert time.time() < end, "nothing happened"

    files = []
    for n, s in enumerate(Maker(4).all()):
        files.append(str(tmp_path / f"{n} {s.kind}.pdf"))
        with open(files[-1], "wb") as f:
            f.write(s.pdf)
    w.until, w.files = until, files
    yield w
    w.answer[0] = True
    try:
        w.close()
    except tk.TclError:
        pass
    assert not w.errors


def all_read(w):
    w.until(lambda: all(t.state in (READY, FAILED) for t in w.tabs))


def test_a_tab_for_every_document(make):
    w = make
    w.take(w.files)
    assert [t.name for t in w.tabs] == ["0 letter.pdf", "1 lab.pdf", "2 consent.pdf", "3 english.pdf"]
    all_read(w)
    assert w.tab is w.tabs[0] and all(t.job.all_hits() for t in w.tabs)
    w.take([w.files[2]])                           # open already: comes to the front, no second tab
    assert len(w.tabs) == 4 and w.tab is w.tabs[2]
    w._step_tab(1)
    w._step_tab(1)
    assert w.tab is w.tabs[0]
    w.close_tab(w.tabs[1])
    assert len(w.tabs) == 3 and w.tab is w.tabs[0] and not w.asked
    w.close_tab()
    assert w.tab.name == "2 consent.pdf"
    w.close_tab()
    w.close_tab()
    assert w.tab is None and w.job is None and not w.tabs


def test_every_tab_keeps_its_page_and_boxes(make):
    w = make
    w.take(w.files[:2])
    all_read(w)
    w.scale(2)
    zoom = w.zoom
    h = next(h for h in w.job.all_hits() if h.tape)
    w.toggle(h)
    w.select(w.tabs[1])
    assert w.zoom != zoom and not w.changed
    w.select(w.tabs[0])
    assert w.zoom == zoom and w.changed
    w.answer[0] = False                            # do not lose the boxes
    w.close_tab()
    assert len(w.tabs) == 2 and w.asked == ["askokcancel"]


def test_saving_in_the_background(make, tmp_path):
    w = make
    w.take(w.files[:2])
    all_read(w)
    w.save()
    first = w.tab
    w.select(w.tabs[1])                            # look at the next one while the first is written
    w.until(lambda: not w.at_work)
    assert first.saved and first.result.ok and first.sign == "✓"
    assert (tmp_path / "0 letter_redacted.pdf").exists()
    w.select(first)
    assert first.result is None                    # was shown


def test_closing_a_document_that_is_being_read(make):
    w = make
    w.take(w.files)
    w.until(lambda: w.tabs[0].state == READING)
    w.close_tab(w.tabs[0])
    all_read(w)
    assert len(w.tabs) == 3 and all(t.state == READY for t in w.tabs)


def test_broken_file_says_so_in_its_tab(make, tmp_path):
    w = make
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"no pdf at all")
    w.take([str(bad), w.files[0]])
    all_read(w)
    assert [t.state for t in w.tabs] == [FAILED, READY] and w.tabs[0].error
    w.save()                                       # nothing to save here
    assert w.tab.state == FAILED


def test_password_is_asked_for(make, tmp_path, monkeypatch):
    import pymupdf
    w = make
    doc = pymupdf.open(w.files[3])
    doc.save(tmp_path / "locked.pdf", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="gizli", owner_pw="x")
    given = ["wrong", "gizli"]
    monkeypatch.setattr(w, "_ask_password", lambda name: given.pop(0))
    w.take([str(tmp_path / "locked.pdf")])
    all_read(w)
    assert w.job.all_hits() and not given


def test_options_count_for_every_tab(make):
    w = make
    w.take(w.files[:2])
    all_read(w)
    w.tape.insert("1.0", "Hemoglobin\nGlukoz")
    w.refresh()
    assert any("Hemoglobin" in h.text for h in w.job.all_hits())
    w.select(w.tabs[1])
    assert any("Glukoz" in h.text for h in w.job.all_hits())


def test_dark_and_light(make):
    w = make
    w.take(w.files[:1])
    all_read(w)
    for _ in range(2):
        before = w.dark.get()
        w._switch_look()
        w.update()
        assert w.dark.get() is not before and w.canvas.cget("background") == w.c["desk"]
        assert w.tape.cget("background") == w.c["card"] and w.tape.cget("foreground") == w.c["text"]
        assert w.tree.get_children()
    assert w._load()["dark"] == w.dark.get()


def test_every_text_exists():
    import pathlib
    import re
    from redactor.texts import text
    code = pathlib.Path(window.__file__).read_text(encoding="utf-8")
    used = re.findall(r"self\.t\([\"'](\w+)[\"']", code) + re.findall(r'self\.t\("(\w+)" if .*? else "(\w+)"\)', code)
    keys = {k for x in used for k in ([x] if isinstance(x, str) else x)} | {"o_protocol", "o_names", "o_codes", "o_flat"}
    for key in keys - {"o_"}:
        assert text(key, "en", 1, 1) and text(key, "tr", 1, 1), key
