"""Photos and other pictures. All of them are made here from invented letters."""
import io

import numpy as np
import pymupdf
import pytest
from PIL import Image

from redactor.pictures import TYPES, even, picture_pages, read_picture, tilt
from synthetic import Maker, photo, places
from test_redactor import run


def _open(path):
    return picture_pages(read_picture(path))


def taped(job, size, place, sample):
    """Share of each secret value in the photo that lies under a tape: {what: 0 to 1}"""
    info, page = job.info[0], job.doc[0]
    move = pymupdf.Matrix(1, 1).prerotate(info.turn + info.lean)
    frame = pymupdf.Rect(0, 0, *size).transform(move)
    k = page.rect.width / frame.width
    tapes, out = [r for r, _ in job.tapes(0)], {}
    for what, r, must in places(sample):
        hit = 0
        for u in np.linspace(0.05, 0.95, 20):
            p = pymupdf.Point(*place(r.x0 + u * r.width, (r.y0 + r.y1) / 2)) * move
            hit += any(pymupdf.Point((p.x - frame.x0) * k, (p.y - frame.y0) * k) in t for t in tapes)
        if must:
            out[what] = min(out.get(what, 1), hit / 20)
    return out


@pytest.mark.parametrize("turn, shadow, long", [(0, 0.5, 1600), (6, 0.5, 2000), (-3, 0.75, 2000)])
def test_phone_photo(tmp_path, turn, shadow, long):
    s = Maker(12).letter()
    im, place = photo(s.pdf, long, turn, shadow)
    data = io.BytesIO()
    im.save(data, "JPEG", quality=80)
    job, r, out = run(tmp_path, data.getvalue(), name="foto.jpg")
    assert not job.info[0].coarse and not job.info[0].unread
    share = taped(job, im.size, place, s)
    assert len(share) > 4 and min(share.values()) > 0.85, share


@pytest.mark.parametrize("kind", ["PNG", "WEBP", "AVIF", "HEIF", "BMP", "GIF", "TIFF"])
def test_kinds_of_picture(tmp_path, kind):
    import pillow_heif
    pillow_heif.register_heif_opener()
    pix = pymupdf.open("pdf", Maker(3).english().pdf)[0].get_pixmap(dpi=170)
    data = io.BytesIO()
    Image.frombytes("RGB", (pix.w, pix.h), pix.samples).save(data, kind)
    end = {"HEIF": ".heic", "TIFF": ".tif"}.get(kind, "." + kind.lower())
    assert end in TYPES
    job, r, out = run(tmp_path, data.getvalue(), name="bild" + end)
    kinds = {h.kind for h in job.all_hits() if h.tape}
    assert r.ok and {"patient", "id", "birth"} <= kinds, (kinds, r.left)


def test_a_photo_lies_as_the_phone_says(tmp_path):
    """Phones store the picture sideways and only note how to turn it. Some hide a second picture behind it."""
    im = Image.new("RGB", (400, 200), "white")
    exif = Image.Exif()
    exif[0x0112] = 6
    im.save(tmp_path / "a.jpg", exif=exif)
    r = _open(str(tmp_path / "a.jpg"))[0].rect
    assert r.height == 2 * r.width
    im.save(tmp_path / "b.jpg", "MPO", save_all=True, append_images=[Image.new("RGB", (100, 50))])
    assert len(_open(str(tmp_path / "b.jpg"))) == 1
    im.save(tmp_path / "c.tif", save_all=True, append_images=[im, im])
    assert len(_open(str(tmp_path / "c.tif"))) == 3


def test_iphone_picture_with_the_wrong_ending(tmp_path):
    import pillow_heif
    pillow_heif.register_heif_opener()
    Image.new("RGB", (400, 200), "white").save(tmp_path / "a.heic")
    (tmp_path / "a.heic").rename(tmp_path / "a.jpg")
    assert _open(str(tmp_path / "a.jpg"))[0].rect.width == 2 * _open(str(tmp_path / "a.jpg"))[0].rect.height


def test_transparent_picture_gets_white_paper(tmp_path):
    im = Image.new("RGBA", (300, 200), (0, 0, 0, 0))
    im.save(tmp_path / "a.png")
    assert _open(str(tmp_path / "a.png"))[0].get_pixmap().pixel(100, 100) == (255, 255, 255)


def test_clean_scan_is_left_alone():
    pix = pymupdf.open("pdf", Maker(1).letter().pdf)[0].get_pixmap(dpi=200, colorspace="gray")
    a = np.frombuffer(pix.samples, np.uint8).reshape(pix.h, pix.stride)[:, :pix.w]
    assert even(a) is a and abs(tilt(a)) < 0.3


@pytest.mark.parametrize("turn", [-7, -2, 4, 9])
def test_tilt(turn):
    im, _ = photo(Maker(2).letter().pdf, 1600, turn)
    assert abs(tilt(even(np.asarray(im.convert("L")))) - turn) < 0.6
