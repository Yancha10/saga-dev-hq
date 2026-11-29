"""Plazas de ejecución: cuántas tareas de Jarvis corren a la vez (según el perfil).

Cada tarea en marcha bloquea un archivo con flock; si el proceso muere, el sistema libera el
bloqueo solo, así que no quedan plazas fantasma. Si no hay plaza libre, la tarea espera turno.
"""
from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path


class Slot:
    def __init__(self, fd: int, index: int):
        self.fd, self.index = fd, index

    def release(self):
        if self.fd is not None:
            fcntl.flock(self.fd, fcntl.LOCK_UN)
            os.close(self.fd)
            self.fd = None

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.release()
        return False


def try_acquire(root: Path, limit: int) -> Slot | None:
    root.mkdir(parents=True, exist_ok=True)
    for i in range(max(1, limit)):
        fd = os.open(root / f"plaza-{i}.lock", os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            continue
        os.ftruncate(fd, 0)
        os.write(fd, str(os.getpid()).encode())
        return Slot(fd, i)
    return None


def acquire(root: Path, limit: int, wait_seconds: float = 3600, poll: float = 5, say=None) -> Slot | None:
    slot = try_acquire(root, limit)
    if slot or wait_seconds <= 0:
        return slot
    if say:
        say(f"Jarvis: ya hay {limit} tarea(s) en marcha; espero turno.")
    end = time.monotonic() + wait_seconds
    while time.monotonic() < end:
        time.sleep(poll)
        slot = try_acquire(root, limit)
        if slot:
            return slot
    return None
