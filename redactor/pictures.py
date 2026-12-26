"""Pictures: opening photos, evening out shadows, and finding out how far a page is tilted."""
import io

import numpy as np
import pillow_heif
import pymupdf
from PIL import Image, ImageCms, ImageFilter, ImageOps, ImageSequence

TYPES = (".jpg", ".jpeg", ".jfif", ".png", ".tif", ".tiff", ".bmp", ".gif", ".webp", ".avif", ".heic", ".heif")
LARGEST = 8000                                     # dots along the long side
Image.MAX_IMAGE_PIXELS = 400_000_000               # an A0 plan at 400 dpi; anything larger is a broken file


def read_picture(path):
    """A photo, a screenshot or a scan of several pages: [(JPEG data, width, height in points)]"""
    pillow_heif.register_heif_opener()             # iPhone. The content counts: some are named .jpg all the same
    out = []
    with Image.open(path) as source:
        for frame in ImageSequence.Iterator(source):
            im = _plain(frame)
            dpi = frame.info.get("dpi", (0, 0))[0]
            dpi = float(dpi) if 100 <= dpi <= 1300 else 96         # phones write 72 or nothing
            data = io.BytesIO()
            im.save(data, "JPEG", quality=95, subsampling=0)
            out.append((data.getvalue(), im.width * 72 / dpi, im.height * 72 / dpi))
            if source.format != "TIFF":            # only a TIFF has pages. A phone hides more in a JPG, such as a
                break                              # brightness map, and a GIF can move: the first picture is the photo
    return out


def picture_pages(pictures):
    """The same as a PDF, one picture per page."""
    doc = pymupdf.open()
    for data, width, height in pictures:
        page = doc.new_page(width=width, height=height)
        page.insert_image(page.rect, stream=data)
    return doc


def _plain(im):
    """Upright, in grey or in ordinary colours, without transparency."""
    profile = im.info.get("icc_profile")
    im = ImageOps.exif_transpose(im)
    if im.mode.startswith("I") or im.mode == "F":  # 16 bits per dot
        a = np.asarray(im).astype(np.float32)
        a -= a.min()
        im = Image.fromarray((a * (255 / max(float(a.max()), 1))).astype(np.uint8))
    if "A" in im.getbands() or "transparency" in im.info:
        im = im.convert("RGBA")
        paper = Image.new("RGB", im.size, "white")
        paper.paste(im, mask=im.getchannel("A"))
        im = paper
    elif profile and im.mode in ("RGB", "CMYK"):   # an iPhone stores other colours than a normal screen
        try:
            im = ImageCms.profileToProfile(im, ImageCms.ImageCmsProfile(io.BytesIO(profile)),
                                           ImageCms.createProfile("sRGB"), outputMode="RGB")
        except (ImageCms.PyCMSError, OSError):
            pass
    if im.mode not in ("L", "RGB"):
        im = im.convert("L" if im.mode == "1" else "RGB")
    if max(im.size) > LARGEST:
        im.thumbnail((LARGEST, LARGEST), Image.LANCZOS)
    return im


def even(gray):
    """Makes the paper white everywhere: takes shadows, the evening light and the grain out of a photo.
    gray: array of the page. A clean scan stays as it is."""
    im = Image.fromarray(gray)
    small = im.reduce(8)                           # the brightness of the paper around every point, without the letters
    paper = small.filter(ImageFilter.MaxFilter(9)).filter(ImageFilter.MinFilter(9)).filter(ImageFilter.GaussianBlur(1))
    p, rough = np.asarray(paper), grain(gray)
    if np.percentile(p, 5) > 0.9 * np.percentile(p, 95) and rough < 6:
        return gray
    light = np.asarray(paper.resize(im.size, Image.BILINEAR)).astype(np.int16)
    a = gray.astype(np.int16)                      # grain around every point, measured where no letters are
    step = np.zeros_like(gray)
    step[:, 4:-4] = np.minimum(np.abs(a[:, 8:] + a[:, :-8] - 2 * a[:, 4:-4]), 255)
    dust = Image.fromarray(step).reduce(8).filter(ImageFilter.MinFilter(5)).filter(ImageFilter.GaussianBlur(5))
    dust = np.asarray(dust.resize(im.size, Image.BILINEAR)).astype(np.int16)
    soft = np.where(dust > 6, np.asarray(im.filter(ImageFilter.GaussianBlur(1))), gray).astype(np.int16)
    out = soft.astype(np.int32) * 255 // np.maximum(light, 30)
    # Letters are clearly darker than the paper, also in a blurred picture. Everything far from a letter is made
    # white: the grain of a dark table top would keep the OCR busy for a minute and give hundreds of false words.
    blurred = np.asarray(im.filter(ImageFilter.GaussianBlur(2))).astype(np.int16)
    ink = light - blurred > np.maximum(np.maximum(light // 7, 10), dust * 3 // 2)
    near = Image.fromarray(ink.astype(np.uint8) * 255).reduce(8).point(lambda v: 255 if v > 8 else 0)
    near = near.filter(ImageFilter.MaxFilter(5)).resize(im.size, Image.NEAREST)
    out[np.asarray(near) == 0] = 255
    return np.minimum(out, 255).astype(np.uint8)


def grain(gray):
    """How noisy is the paper? About the usual difference between neighbouring points."""
    a = gray[::3].astype(np.int16)
    d = np.abs(a[:, 2:] + a[:, :-2] - 2 * a[:, 1:-1])
    return float(np.median(d)) / 1.65


def tilt(gray, most=12.0):
    """Angle in degrees by which the lines of text fall to the right. 0 if there are too few of them."""
    im = Image.fromarray(gray)
    im = im.reduce(max(round(max(im.size) / 900), 1))
    a = np.asarray(im).astype(np.int16)
    around = np.asarray(im.filter(ImageFilter.GaussianBlur(8))).astype(np.int16)
    ys, xs = np.nonzero(a < around - 25)           # ink: darker than what is around it
    if len(xs) < 400:
        return 0.0
    if len(xs) > 60000:
        pick = np.linspace(0, len(xs) - 1, 60000).astype(int)
        ys, xs = ys[pick], xs[pick]

    def sharp(angle, u, v):
        """High if the ink falls into clear lines at this angle."""
        n = np.bincount((v - u * np.tan(np.radians(angle)) + 400).astype(int).clip(0), minlength=100).astype(float)
        return ((n[1:] - n[:-1]) ** 2).sum()

    best = (0.0, 0.0)
    for u, v in ((xs, ys), (ys, -xs + a.shape[1])):              # lines that run across, and lines that run upwards
        coarse = {x: sharp(x, u, v) for x in np.arange(-most, most + 0.1, 0.5)}
        top = max(coarse, key=coarse.get)
        fine = {x: sharp(x, u, v) for x in np.arange(top - 0.5, top + 0.51, 0.1)}
        angle = max(fine, key=fine.get)
        value = fine[angle] / (np.median(list(coarse.values())) + 1)
        if value > best[0]:
            best = (value, float(angle))
    return round(best[1], 1) if best[0] > 1.5 else 0.0
