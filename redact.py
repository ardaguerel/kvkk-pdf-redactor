"""KVKK PDF Redactor. Copyright (C) 2026 Arda GÜREL. Licence: AGPL-3.0, see LICENSE.

python redact.py                    opens the window
python redact.py file.pdf           opens the window with this file (or several)
python redact.py --auto file.pdf    no window: tapes, checks and writes the copy next to the file
"""
import argparse
import multiprocessing
import sys

from redactor import __version__
from redactor.core import Job, NeedPassword, NoAccess
from redactor.detect import Options
from redactor.pool import Processes
from redactor.texts import kind


def automatic(a):
    worst, pool = 0, None
    for path in a.files:
        try:
            job = Job(path, a.password)
        except NeedPassword:
            print(f"{path}: needs a password (--password)")
            worst = 2
            continue
        except Exception as e:
            print(f"{path}: could not be opened ({e})")
            worst = 2
            continue
        if len(job) > 2:                           # for one or two pages it is not worth the start
            pool = pool or Processes()
            job.pool = pool
        job.read()
        job.find(Options(not a.keep_protocol_no, not a.labelled_names_only, not a.keep_addresses, not a.keep_barcodes, a.keep, a.tape))
        try:
            r = job.save(flatten=a.images, strict=True)
        except NoAccess as e:
            print(f"{path}: no copy written, this folder is read-only ({e})")
            worst = 2
            continue
        taped = sum(h.tape for h in job.all_hits())
        print(f"{'PASS  ' if r.ok else 'REVIEW'} {r.path}  ({taped} taped)")
        for page, what, masked in r.left:
            print(f"       {'page ' + str(page) if page else 'file'}: {kind(what, 'en')} {kind(masked, 'en')}")
        worst = max(worst, 0 if r.ok else 1)
    if pool:
        pool.close()
    return worst


def main():
    p = argparse.ArgumentParser(description="Tapes personal data in PDF files. Everything stays on this computer.")
    p.add_argument("files", nargs="*")
    p.add_argument("--auto", action="store_true", help="no window; you still have to read the result")
    p.add_argument("--keep-protocol-no", action="store_true", help='leave the hospital "Protokol No" visible')
    p.add_argument("--labelled-names-only", action="store_true", help="do not tape names that have no label")
    p.add_argument("--keep-addresses", action="store_true", help="do not tape addresses")
    p.add_argument("--keep-barcodes", action="store_true")
    p.add_argument("--keep", action="append", default=[], metavar="TEXT", help="name or code that stays visible")
    p.add_argument("--tape", action="append", default=[], metavar="TEXT", help="extra name or word to tape")
    p.add_argument("--images", action="store_true", help="save every page as an image (strictest)")
    p.add_argument("--password")
    p.add_argument("--version", action="version", version=__version__)
    a = p.parse_args()
    if a.auto:
        if not a.files:
            p.error("--auto needs at least one file")
        return automatic(a)
    from redactor.window import main as window
    window(a.files)
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()               # the Windows program starts itself again for each process
    if sys.stdout is None:                         # the Windows program has no console
        import os
        sys.stdout = sys.stderr = open(os.devnull, "w")
    sys.exit(main())
