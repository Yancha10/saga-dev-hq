"""Comparación de rutas con patrones tipo .gitignore, sin dependencias.

- Un patrón sin "/" se compara con el nombre del archivo, en cualquier carpeta.
- Un patrón con "/" se ancla a la raíz del repo.
- "**" cruza carpetas; "*" y "?" no cruzan "/".
"""
from __future__ import annotations

import re
from functools import lru_cache


@lru_cache(maxsize=512)
def _compile(pattern: str) -> re.Pattern[str]:
    out = []
    i = 0
    while i < len(pattern):
        c = pattern[i]
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif c == "*":
            out.append("[^/]*")
            i += 1
        elif c == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(c))
            i += 1
    return re.compile("^" + "".join(out) + "$")


def match(path: str, pattern: str) -> bool:
    path = path.strip()
    if path.startswith("./"):
        path = path[2:]
    path = path.lstrip("/")
    if "/" not in pattern:
        name = path.rsplit("/", 1)[-1]
        return bool(_compile(pattern).match(name))
    return bool(_compile(pattern.lstrip("/")).match(path))


def match_any(path: str, patterns: list[str]) -> bool:
    return any(match(path, p) for p in patterns)
