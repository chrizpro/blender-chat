# SPDX-License-Identifier: GPL-3.0-or-later
"""
Documentation tools: ``search_manual`` and ``read_doc_page`` (the user manual) and ``search_api_docs``
(the Python API reference, for scripting). They read the local docs folder, so they run on the worker
thread (``source="worker"``), never on Blender's main thread.
"""

from .. import docs
from .base import ToolResult, ToolSpec

__all__ = ("doc_tools",)

_NOT_FOUND = (
    "Blender's documentation was not found on this computer. Set the Docs Folder in the Chat panel's Tools section "
    "(it contains manual/ and api/; the Blender MCP extension ships it). Answer from your own knowledge and say so."
)
_PAGE_CHARS = 4000


def _base(settings):
    return docs.find_docs_dir((settings or {}).get("docs_path", ""))


def _limit(args, default=5):
    try:
        return max(1, min(int(args.get("max_results", default)), 10))
    except (TypeError, ValueError):
        return default


def _format(results, kind):
    lines = []
    for i, r in enumerate(results, 1):
        lines.append("{:d}. {:s}\n   page: {:s}\n   {:s}\n   {:s}".format(i, r["title"], r["path"], r["url"], r["snippet"]))
    tail = "\nUse read_doc_page(path{:s}) for the full text of a page.".format("" if kind == "manual" else ', kind="api"')
    return "\n".join(lines) + tail


def _search(kind):
    def run(args, settings):
        query = (args.get("query") or "").strip() if isinstance(args.get("query"), str) else ""
        if not query:
            return ToolResult("Give a search query.", is_error=True)
        base = _base(settings)
        index = docs.get_index(base, kind) if base else None
        if index is None:
            return ToolResult(_NOT_FOUND, is_error=True)
        results = index.search(query, _limit(args))
        if not results:
            return ToolResult("No pages matched {!r}. Try different words.".format(query))
        return ToolResult(_format(results, kind))

    return run


def _read(args, settings):
    path = (args.get("path") or "").strip() if isinstance(args.get("path"), str) else ""
    kind = "api" if args.get("kind") == "api" else "manual"
    if not path:
        return ToolResult("Give a page path from a search result.", is_error=True)
    base = _base(settings)
    index = docs.get_index(base, kind) if base else None
    if index is None:
        return ToolResult(_NOT_FOUND, is_error=True)
    page = index.page(path)
    if page is None:
        return ToolResult("No {:s} page {!r}. Use a path from search results.".format(kind, path), is_error=True)
    try:
        offset = max(0, int(args.get("offset", 0)))
    except (TypeError, ValueError):
        offset = 0
    text = page["text"]
    chunk = text[offset:offset + _PAGE_CHARS]
    header = "{:s}\n{:s}\n\n".format(page["title"], index.url(page["path"]))
    more = ""
    if offset + _PAGE_CHARS < len(text):
        more = "\n\n[more: call read_doc_page again with offset={:d}]".format(offset + _PAGE_CHARS)
    return ToolResult(header + chunk + more)


def doc_tools():
    return [
        ToolSpec(
            name="search_manual",
            description=(
                "Search Blender's user manual (menus, shortcuts, how features work). Use this for how-do-I questions "
                "and to explain what an option does. Pages often list the menu path and shortcut under :Menu: and "
                ":Shortcut:. Not every task has an exact click path in the manual; if you do not see one, say so "
                "rather than guessing."
            ),
            schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look up, e.g. 'mirror modifier' or 'add a camera'."},
                    "max_results": {"type": "integer", "description": "1-10, default 5."},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            category="DOCS", read_only=True, source="worker", run=_search("manual"),
        ),
        ToolSpec(
            name="read_doc_page",
            description="Read one documentation page found by search_manual or search_api_docs (in chunks).",
            schema={
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "The page path from a search result."},
                    "kind": {"type": "string", "enum": ["manual", "api"], "description": "Default manual."},
                    "offset": {"type": "integer", "description": "Character offset for long pages."},
                },
                "required": ["path"],
                "additionalProperties": False,
            },
            category="DOCS", read_only=True, source="worker", run=_read,
        ),
        ToolSpec(
            name="search_api_docs",
            description=(
                "Search the Blender Python API reference (bpy classes, operators, properties). Only for writing or "
                "fixing scripts, not for ordinary how-do-I questions."
            ),
            schema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "e.g. 'modifiers new' or 'bpy.ops.mesh.primitive_cube_add'."},
                    "max_results": {"type": "integer", "description": "1-10, default 5."},
                },
                "required": ["query"],
                "additionalProperties": False,
            },
            category="SCRIPTDOCS", read_only=True, source="worker", run=_search("api"),
        ),
    ]
