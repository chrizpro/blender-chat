# SPDX-License-Identifier: GPL-3.0-or-later
"""Plain data types shared by the tool layer (no bpy imports)."""

from dataclasses import dataclass, field
from typing import Callable, Optional

__all__ = ("ToolSpec", "ToolResult", "CATEGORIES")

# Display order and labels for the tool toggle UI.
CATEGORIES = (
    ("RUN", "Run code"),
    ("SCENE", "Inspect scene"),
    ("FILE", "Inspect file"),
    ("VISION", "Vision"),
    ("NAV", "Navigate UI"),
    ("DOCS", "Docs"),
    ("SCRIPTDOCS", "Docs for scripting"),
    ("MEMORY", "Memory"),
    ("OTHER", "Other"),
)


@dataclass
class ToolResult:
    text: str = ""
    image_b64: Optional[str] = None
    is_error: bool = False


@dataclass
class ToolSpec:
    name: str
    description: str
    schema: dict
    category: str = "OTHER"
    read_only: bool = True
    source: str = "local"  # "local" (main thread) or "mcp"
    run: Optional[Callable[[dict], ToolResult]] = field(default=None, repr=False)
