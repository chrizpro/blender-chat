# SPDX-License-Identifier: GPL-3.0-or-later
"""Provider dispatch: (provider, transport) -> a ``complete`` function."""

import json
import os

from . import anthropic_api, auth, cli, codex_models, openai_api
from .base import AssistantTurn, AuthError, ProviderError, SessionLost, Stopped

__all__ = ("AssistantTurn", "AuthError", "ProviderError", "SessionLost", "Stopped", "auth", "cli", "codex_models",
           "load_catalog", "get_completer", "resolve_model", "supported_efforts", "context_window")

_CATALOG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "models.json")


def _static_catalog():
    """Read models.json; fall back to a minimal built-in list if it is missing or invalid."""
    try:
        with open(_CATALOG_PATH, "r", encoding="utf-8") as fh:
            return json.load(fh)["providers"]
    except (OSError, ValueError, KeyError):
        return {
            "CODEX": {"label": "Codex (OpenAI)", "models": [
                {"id": "latest", "label": "Latest (auto)", "description": ""},
                {"id": "default", "label": "Account default", "description": ""}], "default": "latest"},
            "CLAUDE": {"label": "Claude", "models": [{"id": "claude-sonnet-5-5", "label": "Sonnet 5.5",
                                                      "description": ""}], "default": "claude-sonnet-5-5"},
        }


_PINNED = ("latest", "default")


def load_catalog():
    """
    Provider/model catalog. models.json is the baseline; Codex's models come from the CLI's live catalog when
    available, so new releases appear without editing this add-on. "Latest (auto)" and "Account default" stay
    first; static entries are only used when the live list cannot be read.
    """
    catalog = _static_catalog()
    live = codex_models.cached_models()
    codex = catalog.get("CODEX")
    if live and codex:
        keep = [dict(m) for m in codex.get("models", []) if m["id"] in _PINNED]
        for m in keep:
            if m["id"] == "latest":
                m["label"] = "Latest ({:s})".format(live[0]["label"])
        known = {m["id"] for m in keep}
        codex = dict(codex, models=keep + [m for m in live if m["id"] not in known])
        catalog = dict(catalog, CODEX=codex)
    return catalog


def resolve_model(provider, model_id):
    """Turn the "latest" placeholder into a real Codex model id ("" means: let the CLI pick)."""
    if provider == "CODEX" and model_id == "latest":
        top = codex_models.latest()
        return top["id"] if top else "default"
    return model_id


def supported_efforts(provider, model_id):
    """Reasoning levels the chosen model accepts."""
    if provider == "CLAUDE":
        return ["low", "medium", "high", "xhigh", "max"]
    return codex_models.efforts_for(model_id)


def context_window(provider, model_id):
    if provider == "CLAUDE":
        return 1_000_000
    m = codex_models.latest() if model_id == "latest" else codex_models.find(model_id)
    return int(m["context_window"]) if m and m.get("context_window") else 0


def get_completer(provider, transport):
    """API transports only; the CLI transport runs through ``chat_state.ChatState._run_cli``."""
    del transport
    return anthropic_api.complete if provider == "CLAUDE" else openai_api.complete
