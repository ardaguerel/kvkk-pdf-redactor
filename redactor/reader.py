"""The second text reader: two small neural networks from PaddleOCR. One finds the lines of writing on a page, the
other reads them. They run on this computer, without a connection.

Tesseract was made for clean print. It cannot read handwriting, and it passes over single words that are scattered
over a picture. This reader can do both. Neither is perfect, so every scanned page is read by both."""
import os
import sys

import numpy as np
from PIL import Image

LONG = 1600                      # dots along the long side when looking for lines
INK, SURE, GROW = 0.2, 0.45, 1.4 # limits for a line of writing, as published with the network
READABLE = 0.6                   # a line read with less certainty than this is only reported as writing
HEIGHT = 48                      # the reading network wants lines of this height
_loaded = None


class NoReader(Exception):
    """The networks could not be started, for example because a Windows library is missing."""


def _load():
    """The two networks and the letters they know. Loaded once in every process, when first needed."""
    global _loaded
    if _loaded is None:
        try:
            _loaded = _start()
        except Exception as e:                     # the program goes on with Tesseract alone, and says so
            _loaded = NoReader(str(e))
    if isinstance(_loaded, NoReader):
        raise _loaded
    return _loaded


def _start():
    import onnxruntime
    onnxruntime.disable_telemetry_events()         # Windows only: it would count which networks are used
    base = getattr(sys, "_MEIPASS", None) or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    how = onnxruntime.SessionOptions()
    how.intra_op_num_threads, how.log_severity_level = 1, 3
    how.enable_cpu_mem_arena = how.enable_mem_pattern = False      # gives the memory back after every page
    nets = [onnxruntime.InferenceSession(os.path.join(base, "models", name), how, providers=["CPUExecutionProvider"])
            for name in ("find.onnx", "read.onnx")]
    with open(os.path.join(base, "models", "letters.txt"), encoding="utf-8") as f:
        letters = [""] + f.read().split("\n")[:-1] + [" "]
    return (*nets, letters)


def _run(net, a):
    return net.run(None, {net.get_inputs()[0].name: a.astype(np.float32)})[0]


def _spots(mask):
    """The connected areas of a mask: [(ys, xs)]"""
    parent, runs, before = [], [], []

    def top(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for y in np.flatnonzero(mask.any(axis=1)):
        edges = np.flatnonzero(np.diff(np.concatenate(([0], mask[y].astype(np.int8), [0]))))
        now = []
        for a, b in zip(edges[::2], edges[1::2]):
            i = len(parent)
            parent.append(i)
            runs.append((y, a, b))
            for y2, a2, b2, j in before:
                if y2 == y - 1 and a2 < b and b2 > a:
                    parent[top(j)] = top(i)
            now.append((y, a, b, i))
        before = now
    out = {}
    for i, run in enumerate(runs):
        out.setdefault(top(i), []).append(run)
    return [(np.concatenate([np.full(b - a, y) for y, a, b in x]), np.concatenate([np.arange(a, b) for _, a, b in x]))
            for x in out.values()]


def find_lines(im):
    """Corners of every line of writing in dots, each a tilted rectangle: (top left, top right, bottom right, bottom left)"""
    k = LONG / max(im.size)
    w, h = (max(round(s * k / 32), 1) * 32 for s in im.size)
    a = np.asarray(im.resize((w, h), Image.BILINEAR), np.float32)[:, :, ::-1] / 255
    a = (a - (0.485, 0.456, 0.406)) / (0.229, 0.224, 0.225)
    p, out = _run(_load()[0], a.transpose(2, 0, 1)[None])[0, 0], []
    for ys, xs in _spots(p > INK):
        if len(xs) < 12 or p[ys, xs].mean() < SURE:
            continue
        c = np.cov(np.stack((xs, ys)))
        angle = 0.5 * np.arctan2(2 * c[0, 1], c[0, 0] - c[1, 1])
        if abs(angle) > np.radians(30):
            angle = 0.0                            # a single letter or a mark
        cos, sin = np.cos(angle), np.sin(angle)
        u, v = xs * cos + ys * sin, ys * cos - xs * sin
        u0, u1, v0, v1 = u.min() - 0.5, u.max() + 0.5, v.min() - 0.5, v.max() + 0.5
        more = (u1 - u0) * (v1 - v0) * GROW / (2 * (u1 - u0 + v1 - v0))        # the network marks only the core
        u0, u1, v0, v1 = u0 - more, u1 + more, v0 - more, v1 + more
        out.append([((x * cos - y * sin + 0.5) * im.width / w, (x * sin + y * cos + 0.5) * im.height / h)
                    for x, y in ((u0, v0), (u1, v0), (u1, v1), (u0, v1))])
    return out


def read_line(im, smaller, q):
    """([(letter, start, end)] with the place along the line from 0 to 1, certainty)"""
    q = np.array(q)
    wide, high = np.hypot(*(q[1] - q[0])), max(np.hypot(*(q[3] - q[0])), 1)
    step = 4 if high > 4 * HEIGHT else 2 if high > 2 * HEIGHT else 1
    if step not in smaller:
        smaller[step] = im.reduce(step)
    w = int(np.clip(round(HEIGHT * wide / high), 16, 3200))
    line = smaller[step].transform((w, HEIGHT), Image.QUAD, (q[[0, 3, 2, 1]] / step).ravel().tolist(), Image.BICUBIC)
    a = np.asarray(line, np.float32)[:, :, ::-1] / 127.5 - 1
    full = max(w, 320)
    a = np.pad(a, ((0, 0), (0, full - w), (0, 0)))
    _, net, letters = _load()
    p = _run(net, a.transpose(2, 0, 1)[None])[0]
    best = p.argmax(axis=1)
    at = np.flatnonzero((best > 0) & np.concatenate(([True], best[1:] != best[:-1])))
    if not len(at):
        return [], 0.0
    unit = full / len(best) / w                    # one step of the network, as a share of the line
    middle, half = (at + 0.5) * unit, 0.55 * HEIGHT / w            # half the width of a wide letter
    cut = (middle[1:] + middle[:-1]) / 2
    start = np.maximum(np.concatenate(([0], cut)), middle - half)
    end = np.minimum(np.concatenate((cut, [1])), middle + half)
    return [(letters[best[i]], s, e) for i, s, e in zip(at, start, end)], float(p[at, best[at]].mean())


def read_picture(im):
    """[(certainty, corners, [[(letter, (x0, y0, x1, y1))] for every word])] for a picture in colours"""
    out, smaller = [], {}
    for q in find_lines(im):
        got, sure = read_line(im, smaller, q)
        (ax, ay), (bx, by), (cx, cy), (dx, dy) = q
        words, word = [], []
        for c, s, e in got + [(" ", 0, 0)]:
            if c in " •·●▪*|":                    # also the dots in front of a list
                if word:
                    words.append(word)
                word = []
                continue
            top, bottom = [(ay + (by - ay) * t) for t in (s, e)], [(dy + (cy - dy) * t) for t in (s, e)]
            slim = 0.14 * (dy - ay)                # the box of a line is higher than its letters
            word.append((c, (ax + (bx - ax) * s, min(top) + slim, ax + (bx - ax) * e, max(bottom) - slim)))
        out.append((sure, q, words))
    return out
