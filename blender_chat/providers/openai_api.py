# SPDX-License-Identifier: GPL-3.0-or-later
"""
Codex / OpenAI models via the Responses API (stateless, ``store: false``).

Non-streaming in this first version. Reasoning items are requested with encrypted content
and replayed verbatim so multi-step tool loops keep their reasoning.
"""

import json

from .base import AssistantTurn, ProviderError, post_json

__all__ = ("complete",)

_URL = "https://api.openai.com/v1/responses"

# Our effort scale -> OpenAI reasoning effort values.
_EFFORT = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}


def _tool_defs(tools):
    return [
        {"type": "function", "name": t["name"], "description": t["description"], "parameters": t["schema"]}
        for t in tools
    ]


def build_input(history):
    # Images are only sent while the model has not yet replied to them (saves tokens on later turns).
    last_tool_index = len(history) - 1 if history and history[-1]["role"] == "tool" else -1
    items = []
    last_user = max((i for i, m in enumerate(history) if m["role"] == "user"), default=-1)
    for i, msg in enumerate(history):
        role = msg["role"]
        if role == "user":
            images = msg.get("images") or []
            text = msg["text"]
            content = []
            if images and i == last_user:
                for img in images:
                    content.append({"type": "input_image", "image_url": "data:{:s};base64,{:s}".format(
                        img.get("media_type", "image/png"), img["b64"])})
            elif images:
                text += "\n[Earlier attachment(s), not resent: {:s}]".format(", ".join(im["name"] for im in images))
            content.append({"type": "input_text", "text": text})
            items.append({"role": "user", "content": content})
        elif role == "assistant":
            raw = msg.get("raw")
            if isinstance(raw, dict) and raw.get("provider") == "CODEX":
                items.extend(raw["output"])
            else:
                if msg.get("text"):
                    items.append({"role": "assistant", "content": [{"type": "output_text", "text": msg["text"]}]})
                for call in msg.get("tool_calls", []):
                    items.append({
                        "type": "function_call",
                        "call_id": call["id"],
                        "name": call["name"],
                        "arguments": json.dumps(call["args"]),
                    })
        elif role == "tool":
            images = []
            for res in msg["results"]:
                text = res["text"] or "(empty)"
                if res.get("image_b64"):
                    if i == last_tool_index:
                        images.append(res["image_b64"])
                    else:
                        text += "\n[image omitted to save tokens]"
                items.append({"type": "function_call_output", "call_id": res["id"], "output": text})
            for data in images:
                items.append({
                    "role": "user",
                    "content": [
                        {"type": "input_text", "text": "Image returned by the previous tool call:"},
                        {"type": "input_image", "image_url": "data:image/png;base64," + data},
                    ],
                })
    return items


def complete(settings, system, history, tools, on_text, should_stop):
    key = settings.get("openai_key")
    if not key:
        raise ProviderError("No OpenAI API key. Add one in Preferences > Add-ons > Blender Chat.")

    body = {
        "model": settings["model"],
        "instructions": system,
        "input": build_input(history),
        "store": False,
        "max_output_tokens": settings["max_tokens"],
        "include": ["reasoning.encrypted_content"],
    }
    effort = _EFFORT.get(settings.get("effort") or "")
    if effort:
        body["reasoning"] = {"effort": effort}
    if tools:
        body["tools"] = _tool_defs(tools)

    headers = {"Authorization": "Bearer " + key, "Content-Type": "application/json"}
    data = post_json(_URL, headers, body, should_stop=should_stop)

    if data.get("error"):
        raise ProviderError(str(data["error"].get("message", data["error"])))

    texts = []
    calls = []
    for item in data.get("output", []):
        kind = item.get("type")
        if kind == "message":
            for part in item.get("content", []):
                if part.get("type") == "output_text":
                    texts.append(part.get("text", ""))
        elif kind == "function_call":
            try:
                args = json.loads(item.get("arguments") or "{}")
                bad = False
            except ValueError:
                args, bad = {}, True
            call = {"id": item["call_id"], "name": item["name"], "args": args}
            if bad:
                call["bad_json"] = True
            calls.append(call)

    text = "".join(texts)
    if text:
        on_text(text)
    u = data.get("usage", {}) or {}
    details = u.get("input_tokens_details", {}) or {}
    status = data.get("status", "")
    if status == "incomplete":
        text += "\n[Response was cut off ({:s}).]".format(str((data.get("incomplete_details") or {}).get("reason", "")))
    return AssistantTurn(
        text=text,
        tool_calls=calls,
        raw={"provider": "CODEX", "output": data.get("output", [])},
        stop_reason=status,
        usage={
            # OpenAI counts cached tokens inside input_tokens; report uncached input separately.
            "input": max(0, u.get("input_tokens", 0) - details.get("cached_tokens", 0)),
            "output": u.get("output_tokens", 0),
            "cache_read": details.get("cached_tokens", 0),
        },
    )
