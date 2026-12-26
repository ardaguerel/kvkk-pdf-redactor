"""Runs page work in several processes at once, or one after the other."""
import multiprocessing
import os
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool

from .pages import LOCK
from .work import warm_up


def _here(work, job):
    with LOCK:
        return work(*job)


class Inline:
    """One page after the other, in this process."""

    @staticmethod
    def run(work, jobs, total, progress=lambda done, total: True):
        """work(*job) for every job, results in order. None if progress() returned False."""
        out = []
        for job in jobs:
            if progress(len(out), total) is False:
                return None
            out.append(_here(work, job))
        progress(total, total)
        return out

    def close(self):
        pass


class Processes:
    """Several pages at the same time. Starts its processes early, so that they are ready when needed."""

    def __init__(self, count=None):
        self.count = count or min(max((os.cpu_count() or 2) - 1, 1), 6)
        self.pool = None
        self._start()

    def _start(self):
        try:
            self.pool = ProcessPoolExecutor(self.count, multiprocessing.get_context("spawn"))
            for _ in range(self.count):
                self.pool.submit(warm_up)
        except (OSError, BrokenProcessPool, RuntimeError):
            self.pool = None

    def run(self, work, jobs, total, progress=lambda done, total: True):
        jobs, waiting, out = iter(jobs), deque(), []
        while True:
            while len(waiting) < 2 * self.count and (job := next(jobs, None)) is not None:
                waiting.append((job, self._submit(work, job)))
            if not waiting:
                break
            if progress(len(out), total) is False:
                for _, f in waiting:
                    if f:
                        f.cancel()
                return None
            job, f = waiting.popleft()
            try:
                out.append(f.result() if f else _here(work, job))
            except BrokenProcessPool:              # a process was killed: finish without it
                self.pool = None
                out.append(_here(work, job))
        progress(total, total)
        return out

    def _submit(self, work, job):
        try:
            return self.pool.submit(work, *job) if self.pool else None
        except (BrokenProcessPool, RuntimeError):
            self.pool = None
            return None

    def close(self):
        if self.pool:
            self.pool.shutdown(wait=False, cancel_futures=True)
            self.pool = None
