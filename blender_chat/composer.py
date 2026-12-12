# SPDX-License-Identifier: GPL-3.0-or-later
"""
Multi-line message box logic (no bpy imports, so it can be unit-tested).

Blender text fields are single-line and only show what you type inside the field, so the Chat panel draws its own
box and a modal operator feeds key presses here. ``edit`` applies one key press to ``(text, cursor, anchor)``;
``layout_lines`` wraps the text into the rows the panel draws, with a caret and the selected rows.

A selection runs between *anchor* and *cursor* (``anchor is None``: nothing selected).
"""

import textwrap

__all__ = ("edit", "layout_lines", "selection", "CARET")

CARET = "|"  # plain ASCII bar: the box-drawing "\u2502" has wide side bearings and showed a gap after the letter


def selection(cursor, anchor):
    """``(start, end)`` of the selected range, or ``None``."""
    if anchor is None or anchor == cursor:
        return None
    return (min(cursor, anchor), max(cursor, anchor))


def _word_left(text, cursor):
    i = cursor
    while i > 0 and text[i - 1].isspace():
        i -= 1
    while i > 0 and not text[i - 1].isspace():
        i -= 1
    return i


def _word_right(text, cursor):
    i = cursor
    while i < len(text) and not text[i].isspace():
        i += 1
    while i < len(text) and text[i].isspace():
        i += 1
    return i


def _line_bounds(text, cursor):
    start = text.rfind("\n", 0, cursor) + 1
    end = text.find("\n", cursor)
    return start, (len(text) if end < 0 else end)


def _move(text, cursor, key, ctrl):
    """Where a movement key takes the cursor, or ``None`` if *key* is not a movement key."""
    if key == "LEFT_ARROW":
        return _word_left(text, cursor) if ctrl else max(0, cursor - 1)
    if key == "RIGHT_ARROW":
        return _word_right(text, cursor) if ctrl else min(len(text), cursor + 1)
    if key == "HOME":
        return 0 if ctrl else _line_bounds(text, cursor)[0]
    if key == "END":
        return len(text) if ctrl else _line_bounds(text, cursor)[1]
    if key in ("UP_ARROW", "DOWN_ARROW"):
        start, end = _line_bounds(text, cursor)
        column = cursor - start
        if key == "UP_ARROW":
            if start == 0:
                return 0
            prev_start = text.rfind("\n", 0, start - 1) + 1
            return min(prev_start + column, start - 1)
        if end >= len(text):
            return len(text)
        next_start = end + 1
        return min(next_start + column, _line_bounds(text, next_start)[1])
    return None


def edit(text, cursor, key, unicode="", shift=False, ctrl=False, paste="", anchor=None):
    """
    Apply one key press. Returns ``(text, cursor, anchor, action)``. *action* is ``None``, ``"send"``, ``"stop"``,
    ``"copy"`` / ``"cut"`` (the caller copies the selection it read *before* this call; cut has already removed it),
    ``"paste_image"`` (Ctrl+V with no text on the clipboard) or ``"ignored"`` (a key the box does not use).

    *key* is a Blender event type (``'BACK_SPACE'``, ``'RET'``...); *unicode* is the typed character, if any.
    """
    cursor = max(0, min(cursor, len(text)))
    if anchor is not None:
        anchor = max(0, min(anchor, len(text)))
    sel = selection(cursor, anchor)

    def replace(new):
        """Insert *new* at the cursor, replacing the selection."""
        start, end = sel if sel else (cursor, cursor)
        return text[:start] + new + text[end:], start + len(new), None

    if key in ("RET", "NUMPAD_ENTER"):
        if shift:
            return (*replace("\n"), None)
        return text, cursor, anchor, "send"
    if key == "ESC":
        return text, cursor, None, "stop"
    if ctrl and key == "A":
        return text, len(text), 0, None
    if ctrl and key == "C":
        return text, cursor, anchor, "copy"
    if ctrl and key == "X":
        if not sel:
            return text, cursor, anchor, "ignored"
        return (*replace(""), "cut")
    if ctrl and key == "V":
        if paste:
            return (*replace(paste.replace("\r\n", "\n").replace("\r", "\n")), None)
        return text, cursor, anchor, "paste_image"
    if key in ("BACK_SPACE", "DEL"):
        if sel:
            return (*replace(""), None)
        if key == "BACK_SPACE":
            if cursor == 0:
                return text, cursor, None, None
            start = _word_left(text, cursor) if ctrl else cursor - 1
            return text[:start] + text[cursor:], start, None, None
        if cursor >= len(text):
            return text, cursor, None, None
        end = _word_right(text, cursor) if ctrl else cursor + 1
        return text[:cursor] + text[end:], cursor, None, None
    target = _move(text, cursor, key, ctrl)
    if target is not None:
        if shift:  # extend (or start) a selection
            return text, target, (cursor if anchor is None else anchor), None
        if sel and key in ("LEFT_ARROW", "RIGHT_ARROW") and not ctrl:  # collapse to the selection's edge
            return text, (sel[0] if key == "LEFT_ARROW" else sel[1]), None, None
        return text, target, None, None
    if key == "TAB":
        return (*replace("    "), None)
    if unicode and unicode >= " " and not ctrl:
        return (*replace(unicode), None)
    return text, cursor, anchor, "ignored"



def _spans(text, width):
    """``(start, end)`` offsets of each wrapped row in *text* (the user's own line breaks are kept)."""
    spans = []
    offset = 0
    for paragraph in text.split("\n"):
        wrapped = textwrap.wrap(paragraph, width, replace_whitespace=False, drop_whitespace=False,
                                break_long_words=True, break_on_hyphens=False, expand_tabs=False) or [""]
        pos = offset
        for row in wrapped:
            spans.append((pos, pos + len(row)))
            pos += len(row)
        offset += len(paragraph) + 1
    return spans


def layout_lines(text, width, cursor=None, anchor=None):
    """
    Wrap *text* to *width* characters per row. Returns ``(rows, caret_row, selected_rows)``: with *cursor* a caret
    is drawn on its row; *selected_rows* is the set of row numbers that contain selected text.
    """
    width = max(8, int(width))
    spans = _spans(text, width)
    sel = selection(cursor, anchor) if cursor is not None else None
    rows, caret_row, selected = [], 0, set()
    for n, (start, end) in enumerate(spans):
        row = text[start:end]
        is_last = n == len(spans) - 1
        next_start = spans[n + 1][0] if not is_last else None
        # The caret belongs to this row if it falls inside it, or at its end when the next row does not start there.
        if cursor is not None and start <= cursor <= end and (cursor < end or is_last or next_start != end):
            row = row[:cursor - start] + CARET + row[cursor - start:]
            caret_row = n
        if sel and start < sel[1] and end > sel[0]:
            selected.add(n)
        elif sel and start == end and sel[0] <= start < sel[1]:  # an empty line inside the selection
            selected.add(n)
        rows.append(row)
    return rows, caret_row, selected
