# SPDX-License-Identifier: GPL-3.0-or-later
"""
Tool registry: local (main-thread) tools plus optional tools discovered from an MCP server.

Everything here is bpy-free except the local tool implementations, so worker threads can
use :func:`run_tool` safely (local tools are bounced to the main thread).
"""

import json

from .base import CATEGORIES, ToolResult, ToolSpec
from .doc_tools import doc_tools
from .inprocess import local_tools
from .mcp_client import McpClient, McpError

__all__ = (
    "CATEGORIES",
    "PRESETS",
    "ToolResult",
    "ToolSpec",
    "all_tools",
    "mcp_status",
    "preset_enabled",
    "refresh_mcp",
    "run_tool",
    "tool_schema_for_provider",
)

_mcp_error = ""
_local = local_tools() + doc_tools()
_SUPERSEDED = frozenset({"search_manual_docs"})  # the MCP server's manual search; ours reads the same files directly
_mcp_tools = []
_mcp_status = "MCP not connected"
_mcp_url = ""


def refresh_mcp(url):
    """Connect to the MCP server and cache its tool list. Safe to call from a worker thread."""
    global _mcp_tools, _mcp_status, _mcp_url, _mcp_error
    _mcp_url = url
    if not url:
        _mcp_tools = []
        _mcp_status = "MCP disabled"
        return _mcp_status
    local_names = {spec.name for spec in _local} | _SUPERSEDED
    try:
        found = McpClient(url, timeout=15.0).list_tools()
    except (McpError, ValueError) as ex:
        _mcp_tools = []
        _mcp_status = "MCP not reachable"
        _mcp_error = str(ex)
        return _mcp_status
    _mcp_tools = [spec for spec in found if spec.name not in local_names]
    _mcp_status = "MCP connected: {:d} tools".format(len(_mcp_tools))
    return _mcp_status


def mcp_status():
    return _mcp_status


def all_tools():
    """Local tools first, then MCP tools (names are unique; local wins on collisions)."""
    return list(_local) + list(_mcp_tools)


def tool_schema_for_provider(spec):
    return {"name": spec.name, "description": spec.description, "schema": spec.schema}


# Presets map to sets of categories plus per-tool overrides.
PRESETS = {
    "CHAT": ("Chat only", lambda spec: False),
    "READONLY": ("Read-only", lambda spec: spec.read_only and spec.category != "VISION"),
    "STANDARD": (
        "Standard",
        lambda spec: spec.name == "execute_script"
        or (spec.read_only and spec.category in {"SCENE", "VISION", "DOCS", "MEMORY"}),
    ),
    "FULL": ("Full", lambda spec: True),
}


def preset_enabled(preset, spec):
    return bool(PRESETS[preset][1](spec))


def run_tool(spec, arguments, settings, run_on_main):
    """
    Execute *spec* with *arguments*; returns a :class:`ToolResult`.

    ``run_on_main`` is ``mainthread.call``. Local tools run there; MCP tools run on the
    calling worker thread.
    """
    limit = int(settings.get("max_tool_chars", 8000))
    try:
        if spec.source == "mcp":
            result = McpClient(settings["mcp_url"]).call_tool(spec.name, arguments)
        elif spec.source == "worker":
            result = spec.run(arguments, settings)
        elif spec.name == "execute_script":
            if settings.get("script_backend") == "MCP":
                result = McpClient(settings["mcp_url"]).call_tool("execute_blender_code", arguments)
            else:
                result = run_on_main(spec.run, arguments, limit)
        else:
            result = run_on_main(spec.run, arguments)
    except (McpError, TimeoutError, RuntimeError) as ex:
        return ToolResult("Tool {:s} failed: {!s}".format(spec.name, ex), is_error=True)
    except Exception as ex:  # pylint: disable=broad-exception-caught
        return ToolResult("Tool {:s} crashed: {!r}".format(spec.name, ex), is_error=True)
    if limit and len(result.text) > limit:  # Max Tool Output Characters
        result.text = result.text[:limit] + "\n...[truncated]"
    return result


def dump_args(arguments):
    try:
        return json.dumps(arguments, default=repr)
    except (TypeError, ValueError):
        return repr(arguments)
