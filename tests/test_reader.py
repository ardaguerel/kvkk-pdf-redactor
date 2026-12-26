"""The second text reader, on pictures made here: every letter a little turned, moved and different in size."""
import io
import random

import pytest
from PIL import Image, ImageDraw, ImageFont

from redactor import reader
from redactor.core import Job
from redactor.rules import fold

NAMES = [["Luke", "Madison"], ["Ayşe", "Mehmet"], ["William", "Hannah"], ["Nathan", "Zeynep"], ["Burak", "Evelyn"]]


def uneven(seed=1):
    """A list of names in uneven coloured letters on lined paper. Returns the picture and the middle of each name."""
    rnd, im, at = random.Random(seed), Image.new("RGB", (1500, 1000), (250, 246, 232)), {}
    d, colours = ImageDraw.Draw(im), [(170, 40, 60), (30, 70, 150), (40, 110, 60), (70, 50, 40)]
    for y in range(120, 1000, 90):
        d.line((0, y, 1500, y + 4), (190, 205, 225), 2)
    for r, line in enumerate(NAMES):
        for c, name in enumerate(line):
            x, y, colour = 160 + 680 * c, 90 + 170 * r, rnd.choice(colours)
            start = x
            for ch in name:
                font = ImageFont.load_default(rnd.randint(78, 96))
                w = int(d.textlength(ch, font))
                one = Image.new("L", (w + 40, 150), 0)
                ImageDraw.Draw(one).text((20, 15), ch, 255, font)
                one = one.rotate(rnd.uniform(-9, 9), Image.BICUBIC)
                im.paste(Image.new("RGB", one.size, colour), (x - 20, y + rnd.randint(-7, 7)), one)
                x += w + rnd.randint(0, 5)
            at[name] = ((start + x) / 2, y + 65)
    return im, at


def test_reads_uneven_letters():
    im, at = uneven()
    got = {fold("".join(c for c, _ in word)): word for sure, _, words in reader.read_picture(im) for word in words if sure > reader.READABLE}
    right = [n for n in at if fold(n) in got]
    assert len(right) >= 9, sorted(got)
    for n in right:                                # and at the right place
        boxes = [b for _, b in got[fold(n)]]
        x0, x1 = min(b[0] for b in boxes), max(b[2] for b in boxes)
        assert x0 < at[n][0] < x1 and abs((x0 + x1) / 2 - at[n][0]) < 60, n


def test_list_of_names_in_a_picture(tmp_path):
    im, at = uneven(2)
    im.save(tmp_path / "list.png")
    job = Job(str(tmp_path / "list.png"))
    job.read()
    job.find()
    k = job.doc[0].rect.width / im.width
    tapes = [r for r, _ in job.tapes(0)]
    missed = [n for n, (x, y) in at.items() if not any(r.contains((x * k, y * k)) for r in tapes)]
    assert not missed
    assert job.save().ok


def test_goes_on_without_the_reader(tmp_path, monkeypatch):
    """On a computer where the networks do not start, print is still read, and the user is told."""
    monkeypatch.setattr(reader, "_loaded", reader.NoReader("missing library"))
    from synthetic import Maker, scan
    (tmp_path / "x.pdf").write_bytes(scan(Maker(5).letter().pdf, seed=1, dpi=200))
    job = Job(str(tmp_path / "x.pdf"))
    job.read()
    job.find()
    assert job.info[0].print_only and any(h.tape for h in job.all_hits())
