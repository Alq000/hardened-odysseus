"""titan: vLLM sleep level 1 with the weights' backup in a FILE (page cache) instead of pinned RAM.

Why: level 1 copies the weights to host RAM and wakes in ~1 s, but vLLM's backup is anonymous memory registered
with CUDA (pinned): it can't be swapped or dropped, and it stays allocated after waking (measured 2026-12-27 on
qwen4: +38 GiB RSS, MemAvailable -38 GiB, for as long as the server runs). Level 2 (drop the weights, reload from
disk) fails on qwen4: the in-place reload re-creates the 9.54 GiB ngram_embedding table while the woken weights
already fill the card (CUDA OOM).

What this does: vLLM's allocator asks `CuMemAllocator._create_cpu_backup(nbytes)` (a documented subclass hook)
for the backup buffer. Here that buffer is a MAP_SHARED mapping of one file per GPU worker, in TITAN_SLEEP_DIR
on a real disk (not tmpfs). The copy GPU -> file fills the page cache; the kernel writes it back and can then drop
those pages when anything else needs RAM (a game). Waking copies file -> GPU: from RAM if the pages are still
cached, else from disk. Nothing is pinned or locked.

TITAN_SLEEP_WRITE_ONCE=1 (default): the weights are copied to the file on the first sleep only; later sleeps just
release the GPU memory (no 2nd write of the same bytes = no disk wear, faster sleep). Only valid while the weights
never change in place (true for a plain served model; turn it off for live weight edits).

Load: vllm serve ... --enable-sleep-mode --worker-extension-cls titan_sleep_file.TitanSleepFile
      with this file's folder on PYTHONPATH and TITAN_SLEEP_DIR set. Without TITAN_SLEEP_DIR it changes nothing.
The files (one per worker, the size of that worker's weights) are deleted at start and at exit.
"""
import mmap
import os
import threading

import torch

from vllm.device_allocator import cumem

DIR = os.environ.get("TITAN_SLEEP_DIR", "")
WRITE_ONCE = os.environ.get("TITAN_SLEEP_WRITE_ONCE", "1") == "1"
PAGE = mmap.PAGESIZE


class _File:
    """One growing backup file per worker; every backup buffer is a page-aligned MAP_SHARED slice of it."""

    def __init__(self, path):
        self.path, self.lock, self.end = path, threading.Lock(), 0
        self.regions = {}          # buffer address -> [size, written once?]
        if os.path.exists(path):
            os.unlink(path)
        self.fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600)

    def buffer(self, nbytes):
        size = -(-nbytes // PAGE) * PAGE
        with self.lock:
            off, self.end = self.end, self.end + size
            os.ftruncate(self.fd, self.end)
        m = mmap.mmap(self.fd, size, flags=mmap.MAP_SHARED, prot=mmap.PROT_READ | mmap.PROT_WRITE, offset=off)
        t = torch.frombuffer(m, dtype=torch.uint8)[:nbytes]
        t._titan_mmap = m              # keep the mapping alive as long as the tensor
        self.regions[t.data_ptr()] = [nbytes, False]
        return t

    def close(self):
        try:
            os.close(self.fd)
            os.unlink(self.path)
        except OSError:
            pass


_file = None
_HOOKS = ("_create_cpu_backup", "_release_cpu_backup", "_copy")
_missing = [h for h in _HOOKS if not hasattr(cumem.CuMemAllocator, h)]
if DIR and _missing:      # older vLLM builds (e.g. glm53's image) don't have the allocator hooks: say so, don't guess
    raise ImportError(f"titan_sleep_file: this vLLM's CuMemAllocator has no {', '.join(_missing)} hook(s); "
                      f"start without --worker-extension-cls titan_sleep_file.TitanSleepFile")
_orig_copy = getattr(cumem.CuMemAllocator, "_copy", None)


def _create_cpu_backup(size_in_bytes):
    return _file.buffer(size_in_bytes)


def _release_cpu_backup(backup):
    if _file is not None:
        _file.regions.pop(backup.data_ptr(), None)


def _copy(src_ptr, dst_ptr, nbytes):
    """GPU -> our file a 2nd time with WRITE_ONCE: the file already holds these exact bytes, skip the copy."""
    r = _file.regions.get(dst_ptr) if _file is not None else None
    if r is not None and WRITE_ONCE and r[1] and r[0] == nbytes:
        return
    _orig_copy(src_ptr, dst_ptr, nbytes)
    if r is not None:
        r[1] = True


class TitanSleepFile:
    """vLLM worker extension (mixed into each GPU worker)."""

    def init_worker_extension(self):
        global _file
        if not DIR:
            return
        os.makedirs(DIR, mode=0o700, exist_ok=True)
        rank = getattr(self, "rank", None)
        _file = _File(os.path.join(DIR, f"weights-rank{rank if rank is not None else os.getpid()}.bin"))
        cumem.CuMemAllocator._create_cpu_backup = staticmethod(_create_cpu_backup)
        cumem.CuMemAllocator._release_cpu_backup = staticmethod(_release_cpu_backup)
        cumem.CuMemAllocator._copy = staticmethod(_copy)

    def destroy_worker_extension(self):
        if _file is not None:
            _file.close()
