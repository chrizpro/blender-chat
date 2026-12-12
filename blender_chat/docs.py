# SPDX-License-Identifier: GPL-3.0-or-later
"""
Local search over Blender's documentation (no bpy imports, so it can be unit-tested).

The Blender Lab MCP extension ships two sets of reStructuredText files:
- ``manual/``: the user manual (menus, shortcuts, features): what most people need.
- ``api/``: the Python API reference: only useful when writing scripts.

This module finds that folder, builds a small in-memory index on first use and answers searches with a
cleaned snippet, the page path and the public docs.blender.org URL.
"""

import math
import os
import re
import sys

__all__ = ("find_docs_dir", "get_index", "DocIndex", "clean_rst", "MANUAL_URL")

MANUAL_URL = "https://docs.blender.org/manual/en/latest/{:s}.html"
_API_URL = "https://docs.blender.org/api/current/{:s}.html"

_STOP = frozenset("a an and are as at be by can do does for from how i in is it its me my of on or the to use using what when where which with you your".split())
_WORD = re.compile(r"[a-z0-9_]{2,}")
_NICHE = ("grease_pencil/", "movie_clip/", "addons/", "video_editing/", "compositing/")
_ROLE = re.compile(r":[a-zA-Z_-]+:`([^`]*)`")
_TARGET = re.compile(r"^(.*?)\s*<[^>]*>$")
_UNDERLINE = re.compile(r"^([=\-~^\"'`#*+._:])\1{2,}\s*$")


def _candidate_dirs(custom):
    if custom:
        yield custom
    env = os.environ.get("BLENDER_CHAT_DOCS")
    if env:
        yield env
    tail = os.path.join("Claude Extensions", "ant.dir.gh.blender.blender-mcp", "blmcp", "data")
    home = os.path.expanduser("~")
    if os.name == "nt":
        yield os.path.join(os.environ.get("APPDATA", os.path.join(home, "AppData", "Roaming")), "Claude", tail)
    elif sys.platform == "darwin":
        yield os.path.join(home, "Library", "Application Support", "Claude", tail)
    else:
        yield os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(home, ".config")), "Claude", tail)


def find_docs_dir(custom=""):
    """Return the folder that contains ``manual/`` and/or ``api/``, or ``""`` if none was found."""
    for path in _candidate_dirs(custom):
        path = os.path.expanduser(path)
        for base in (path, os.path.join(path, "data")):
            if os.path.isdir(os.path.join(base, "manual")) or os.path.isdir(os.path.join(base, "api")):
                return base
    return ""


def clean_rst(text):
    """Strip the reStructuredText markup that gets in the way of reading: roles, directives, underlines."""
    out = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(".. ") and "::" in stripped:
            continue  # directive line (figure, note, only...). Its indented content is kept as plain text.
        if stripped.startswith(".. _") or stripped.startswith(".. |"):
            continue
        if _UNDERLINE.match(stripped):
            continue
        if stripped.startswith(":") and stripped[1:2].isalpha() and ":" in stripped[1:] and "`" not in stripped:
            continue  # field list option such as :maxdepth: 1
        out.append(line)
    text = "\n".join(out)

    def role(match):
        inner = match.group(1)
        found = _TARGET.match(inner)
        return found.group(1) if found else inner

    text = _ROLE.sub(role, text)
    text = text.replace("``", "")
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _title(raw, fallback):
    lines = raw.splitlines()
    for i in range(len(lines) - 1):
        if lines[i].strip() and _UNDERLINE.match(lines[i + 1].strip()) and len(lines[i + 1].strip()) >= len(lines[i].strip()) // 2:
            if not lines[i].strip().startswith(".."):
                return _ROLE.sub(lambda m: m.group(1), lines[i].strip().replace("``", ""))
    return fallback


def _stem(word):
    """Very light stemming so 'cameras' matches 'camera' and 'modifiers' matches 'modifier'."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 5 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _tokens(text):
    return [_stem(w) for w in _WORD.findall(text.lower()) if w not in _STOP]


class DocIndex:
    """In-memory index over one ``.rst`` tree."""

    def __init__(self, root, kind):
        self.root = root
        self.kind = kind  # "manual" or "api"
        self.pages = []  # dicts: path, title, text, terms (token -> count), title_terms
        self.df = {}
        self._build()

    def _build(self):
        for folder, _dirs, files in os.walk(self.root):
            for name in files:
                if not name.endswith(".rst"):
                    continue
                full = os.path.join(folder, name)
                rel = os.path.relpath(full, self.root).replace(os.sep, "/")
                try:
                    with open(full, "r", encoding="utf-8", errors="replace") as fh:
                        raw = fh.read()
                except OSError:
                    continue
                text = clean_rst(raw)
                title = _title(raw, os.path.splitext(name)[0].replace("_", " ").title())
                terms = {}
                for tok in _tokens(text):
                    terms[tok] = terms.get(tok, 0) + 1
                title_only = set(_tokens(title))
                self.pages.append({
                    "path": rel[:-4], "title": title, "text": text, "terms": terms, "title_only": title_only,
                    "title_terms": title_only | set(_tokens(rel[:-4].replace("/", " ").replace("_", " "))),
                })
                for tok in terms:
                    self.df[tok] = self.df.get(tok, 0) + 1

    def url(self, path):
        return (MANUAL_URL if self.kind == "manual" else _API_URL).format(path)

    def search(self, query, limit=5):
        q = _tokens(query)
        if not q or not self.pages:
            return []
        n = len(self.pages)
        scored = []
        phrase = " ".join(query.lower().split())
        for page in self.pages:
            score = 0.0
            for tok in q:
                idf = math.log(1.0 + n / (1 + self.df.get(tok, 0)))
                tf = page["terms"].get(tok, 0)
                if tf:
                    score += (1.0 + math.log(tf)) * idf
                if tok in page["title_terms"]:
                    score += 6.0 * idf
            if score and len(q) > 1 and phrase in page["text"].lower():
                score += 4.0
            if score and page["title_only"] and page["title_only"] <= set(q):
                score += 8.0  # The whole title is what was asked for ("Cameras" for "add a camera")
            if page["path"].startswith(_NICHE):
                score *= 0.75  # Grease Pencil / tracking / add-on pages shadow the general ones otherwise
            if score:
                scored.append((score, page))
        scored.sort(key=lambda item: item[0], reverse=True)
        results = []
        for score, page in scored[:limit]:
            results.append({"title": page["title"], "path": page["path"], "url": self.url(page["path"]),
                            "snippet": self._snippet(page["text"], q), "score": round(score, 1)})
        return results

    @staticmethod
    def _snippet(text, tokens, width=320):
        low = text.lower()
        best = None
        for tok in sorted(set(tokens), key=len, reverse=True):
            pos = low.find(tok[:max(3, len(tok) - 1)])
            if pos != -1:
                best = pos
                break
        start = max(0, (best or 0) - width // 4)
        chunk = " ".join(text[start:start + width].split())
        return ("..." if start else "") + chunk + ("..." if start + width < len(text) else "")

    def page(self, path):
        path = path[:-5] if path.endswith(".html") else path[:-4] if path.endswith(".rst") else path
        for page in self.pages:
            if page["path"] == path:
                return page
        return None


_cache = {}


def get_index(base, kind):
    """Cached index for ``base/<kind>`` (built on first use), or ``None`` if that folder does not exist."""
    root = os.path.join(base, kind)
    if not os.path.isdir(root):
        return None
    key = (root, kind)
    if key not in _cache:
        _cache[key] = DocIndex(root, kind)
    return _cache[key]
