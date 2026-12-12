# SPDX-License-Identifier: GPL-3.0-or-later
"""
Claude via the Messages API (raw HTTPS + SSE, because Blender's Python has no Anthropic SDK).

Notes that follow the current API rules:
- Thinking is adaptive (``thinking: {type: adaptive}``); ``budget_tokens`` is rejected on current models.
- Effort goes in ``output_config.effort``.
- Sampling parameters are never sent (several current models reject non-default values).
- Thinking blocks are stored verbatim in ``AssistantTurn.raw`` and replayed unchanged.
"""

import json

from .base import AssistantTurn, ProviderError, iter_sse, open_request

__all__ = ("complete",)

_URL = "https://api.anthropic.com/v1/messages"
_VERSION = "2023-06-01"


def _tool_defs(tools):
    return [{"name": t["name"], "description": t["description"], "input_schema": t["schema"]} for t in tools]


def _result_block(res, allow_image):
    content = [{"type": "text", "text": res["text"] or "(empty)"}]
    if res.get("image_b64") and allow_image:
        content.append({
            "type": "image",
            "source": {"type": "base64", "media_type": "image/png", "data": res["image_b64"]},
        })
    elif res.get("image_b64"):
        content[0]["text"] += "\n[image omitted to save tokens]"
    block = {"type": "tool_result", "tool_use_id": res["id"], "content": content}
    if res.get("is_error"):
        block["is_error"] = True
    return block


def build_messages(history):
    """Convert neutral history entries into Messages API messages."""
    # Images are only sent while the model has not yet replied to them (saves tokens on later turns).
    last_tool_index = len(history) - 1 if history and history[-1]["role"] == "tool" else -1
    out = []
    last_user = max((i for i, m in enumerate(history) if m["role"] == "user"), default=-1)
    for i, msg in enumerate(history):
        role = msg["role"]
        if role == "user":
            content = []
            images = msg.get("images") or []
            text = msg["text"]
            if images and i == last_user:
                for img in images:
                    content.append({"type": "image", "source": {
                        "type": "base64", "media_type": img.get("media_type", "image/png"), "data": img["b64"]}})
            elif images:  # Older turns keep a placeholder only, to save tokens.
                text += "\n[Earlier attachment(s), not resent: {:s}]".format(", ".join(im["name"] for im in images))
            content.append({"type": "text", "text": text})
            out.append({"role": "user", "content": content})
        elif role == "assistant":
            raw = msg.get("raw")
            if isinstance(raw, dict) and raw.get("provider") == "CLAUDE":
                content = raw["content"]
            else:
                content = []
                if msg.get("text"):
                    content.append({"type": "text", "text": msg["text"]})
                for call in msg.get("tool_calls", []):
                    content.append({"type": "tool_use", "id": call["id"], "name": call["name"], "input": call["args"]})
            if content:
                out.append({"role": "assistant", "content": content})
        elif role == "tool":
            blocks = [_result_block(r, allow_image=(i == last_tool_index)) for r in msg["results"]]
            out.append({"role": "user", "content": blocks})
    return out


def complete(settings, system, history, tools, on_text, should_stop):
    key = settings.get("anthropic_key")
    if not key:
        raise ProviderError("No Anthropic API key. Add one in Preferences > Add-ons > Blender Chat.")

    body = {
        "model": settings["model"],
        "max_tokens": settings["max_tokens"],
        "system": system,
        "messages": build_messages(history),
        "stream": True,
    }
    if settings.get("adaptive_thinking", True):
        body["thinking"] = {"type": "adaptive"}
    if settings.get("effort"):
        body["output_config"] = {"effort": settings["effort"]}
    if settings.get("prompt_caching", True):
        body["cache_control"] = {"type": "ephemeral"}
    if tools:
        body["tools"] = _tool_defs(tools)

    headers = {
        "x-api-key": key,
        "anthropic-version": _VERSION,
        "content-type": "application/json",
        "accept": "text/event-stream",
    }

    blocks = {}  # index -> accumulating block
    order = []
    usage = {}
    stop_reason = ""
    stop_details = None

    with open_request(_URL, headers, body, timeout=600.0, should_stop=should_stop) as response:
        for event, data in iter_sse(response, should_stop):
            kind = data.get("type", event)
            if kind == "message_start":
                u = data.get("message", {}).get("usage", {})
                usage["input"] = u.get("input_tokens", 0)
                usage["cache_read"] = u.get("cache_read_input_tokens", 0)
                usage["cache_write"] = u.get("cache_creation_input_tokens", 0)
            elif kind == "content_block_start":
                index = data["index"]
                block = dict(data["content_block"])
                if block.get("type") == "tool_use":
                    block["_json"] = ""
                elif block.get("type") == "text":
                    block.setdefault("text", "")
                elif block.get("type") == "thinking":
                    block.setdefault("thinking", "")
                    block.setdefault("signature", "")
                blocks[index] = block
                order.append(index)
            elif kind == "content_block_delta":
                block = blocks.get(data["index"])
                delta = data.get("delta", {})
                dtype = delta.get("type")
                if block is None:
                    continue
                if dtype == "text_delta":
                    block["text"] += delta.get("text", "")
                    on_text(delta.get("text", ""))
                elif dtype == "input_json_delta":
                    block["_json"] += delta.get("partial_json", "")
                elif dtype == "thinking_delta":
                    block["thinking"] += delta.get("thinking", "")
                elif dtype == "signature_delta":
                    block["signature"] += delta.get("signature", "")
            elif kind == "message_delta":
                d = data.get("delta", {})
                stop_reason = d.get("stop_reason") or stop_reason
                stop_details = d.get("stop_details") or stop_details
                u = data.get("usage", {})
                if "output_tokens" in u:
                    usage["output"] = u["output_tokens"]
            elif kind == "error":
                err = data.get("error", {})
                raise ProviderError("{:s}: {:s}".format(str(err.get("type", "error")), str(err.get("message", err))))

    content = []
    text_parts = []
    calls = []
    for index in order:
        block = blocks[index]
        if block.get("type") == "tool_use":
            raw_json = block.pop("_json", "")
            try:
                args = json.loads(raw_json) if raw_json else {}
            except ValueError:
                args = {}
                block["_bad_json"] = True
            block["input"] = args
            if block.get("_bad_json"):
                block.pop("_bad_json")
                calls.append({"id": block["id"], "name": block["name"], "args": {}, "bad_json": True})
            else:
                calls.append({"id": block["id"], "name": block["name"], "args": args})
        elif block.get("type") == "text":
            text_parts.append(block.get("text", ""))
        content.append(block)

    if stop_reason == "refusal":
        category = (stop_details or {}).get("category")
        text_parts.append("[The model declined this request{:s}.]".format(" (" + str(category) + ")" if category else ""))
    elif stop_reason == "max_tokens":
        text_parts.append("[Output was cut off at the max token limit. Raise it in Advanced settings.]")

    if stop_reason == "max_tokens":
        # A truncated turn can't be answered with tool results; drop its tool_use blocks.
        content = [b for b in content if b.get("type") != "tool_use"]
        calls = []

    return AssistantTurn(
        text="".join(text_parts),
        tool_calls=calls,
        raw={"provider": "CLAUDE", "content": content},
        stop_reason=stop_reason,
        usage=usage,
    )
