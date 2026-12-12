# SPDX-License-Identifier: GPL-3.0-or-later
"""Add-on preferences, tool toggles and the settings snapshot handed to worker threads."""

import os

import bpy
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    EnumProperty,
    IntProperty,
    StringProperty,
)

from . import providers, tools

__all__ = (
    "HIDDEN_SETTINGS",
    "ToolToggle",
    "ChatPreferences",
    "get_prefs",
    "snapshot_settings",
    "sync_tool_toggles",
    "apply_preset",
    "enabled_specs",
    "effective_effort",
    "compact_threshold",
    "apply_new_defaults",
    "classes",
)

_model_items_cache = []


def catalog():
    """Current provider/model catalog (Codex models follow the CLI's live list, so call this, don't cache it)."""
    return providers.load_catalog()

EFFORT_ITEMS = (
    ('low', "Low", "Fastest and cheapest; fine for simple edits"),
    ('medium', "Medium", "Balanced"),
    ('high', "High", "More careful reasoning"),
    ('xhigh', "Extra High", "Deep reasoning for hard tasks"),
    ('max', "Max", "Maximum reasoning depth"),
    ('ultra', "Ultra", "Codex only: maximum reasoning with automatic task delegation (slowest, most usage)"),
)
_EFFORT_LABELS = {key: label for key, label, _d in EFFORT_ITEMS}

# The settings layout changed in 0.2: Codex first, latest model, memory per .blend. Bumping this re-applies them once.
# 3 (0.2.1): the settings in HIDDEN_SETTINGS left the panel and are reset to their defaults once.
DEFAULTS_VERSION = 3

# PARTIALLY DEPRECATED (0.2.1): these settings are no longer shown in the Chat panel, to keep it short and leave fewer
# combinations to break. The code behind them is kept and still honours them, so the add-on behaves exactly as with
# their default values. Each property also carries Blender's 'HIDDEN' flag (the closest thing Python/Blender has to a
# deprecation attribute). To bring one back, draw it again in ui._SettingsMixin and drop it from this list.
HIDDEN_SETTINGS = (
    "max_tokens", "adaptive_thinking", "prompt_caching",          # request tuning: defaults suit current models
    "image_max_dim", "max_images",                                # attachment limits
    "steps_collapsed", "max_text_lines", "max_code_lines",        # chat display
    "max_steps", "history_turns", "max_tool_chars",               # agent loop limits
    "scene_context", "auto_compact", "context_warn_tokens",       # context and long chats
    "max_chat_turns", "retry_after_login", "codex_lean",
)


def _model_items(self, _context):
    global _model_items_cache
    models = catalog().get(self.provider, {}).get("models", [])
    items = [(m["id"], m["label"], m.get("description", ""), i) for i, m in enumerate(models)]
    items.append(('CUSTOM', "Custom...", "Type any model ID below", len(items)))
    _model_items_cache = items  # Keep a reference; Blender reads these lazily.
    return _model_items_cache


def _get_model(self):
    """The enum is a view of ``model_id``: lists change when Codex ships models, a stored index would drift."""
    items = _model_items(self, None)
    for ident, _label, _desc, number in items:
        if ident == self.model_id:
            return number
    default = catalog().get(self.provider, {}).get("default")
    for ident, _label, _desc, number in items:
        if ident == default:
            return number
    return 0


def _set_model(self, value):
    for ident, _label, _desc, number in _model_items(self, None):
        if number == value:
            self.model_id = ident
            return


def _on_provider_changed(self, _context):
    ids = {m["id"] for m in catalog().get(self.provider, {}).get("models", [])}
    default = catalog().get(self.provider, {}).get("default")
    # Re-picking the same provider must not throw away the chosen (or custom) model.
    if default and self.model_id not in ids and self.model_id != 'CUSTOM':
        self.model_id = default
    if self.transport == 'CLI':
        from . import ui  # late import: ui imports this module
        ui.check_login_async(self, self.provider)


def _on_mcp_changed(self, _context):
    """Switching the MCP server off (or changing its URL) must change the tool list right away, not on next start."""
    from . import ui  # late import: ui imports this module
    if self.use_mcp and not bpy.app.online_access:
        return  # Connecting needs online access; switching off always clears the list.
    ui.start_mcp_refresh(self)


class ToolToggle(bpy.types.PropertyGroup):
    name: StringProperty()
    enabled: BoolProperty(default=False)


class ChatPreferences(bpy.types.AddonPreferences):
    bl_idname = __package__

    # Provider / model
    provider: EnumProperty(
        name="Provider",
        # Fixed numbers keep settings saved by 0.1 (Claude=0, Codex=1) meaning the same thing.
        items=(
            ('CODEX', "Codex (OpenAI)", "Use your ChatGPT / Codex login (recommended)", 'NONE', 1),
            ('CLAUDE', "Claude", "Use the Claude CLI or an Anthropic API key", 'NONE', 0),
        ),
        default='CODEX',
        update=_on_provider_changed,
    )
    transport: EnumProperty(
        name="Connection",
        items=(
            ('API', "API key", "Call the provider's HTTPS API directly with your key"),
            ('CLI', "Login (CLI)", "Use your installed claude / codex CLI and its login. No API key needed"),
        ),
        default='CLI',
    )
    model_choice: EnumProperty(name="Model", items=_model_items, get=_get_model, set=_set_model)
    model_id: StringProperty(name="Model ID (stored)", default="latest", options={'HIDDEN'})
    custom_model: StringProperty(name="Model ID", description="Used when Model is set to Custom")
    effort: EnumProperty(
        name="Effort", items=EFFORT_ITEMS, default='medium',
        description="How hard the model thinks. If the model does not support a level, the nearest lower one is used",
    )
    max_tokens: IntProperty(name="Max Output Tokens", default=16000, min=1024, max=64000, options={'HIDDEN'})  # partially deprecated: see HIDDEN_SETTINGS
    adaptive_thinking: BoolProperty(
        name="Adaptive Thinking (Claude)",
        description="Send thinking:{type:adaptive}. Turn off only for custom models that reject it",
        default=True,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    prompt_caching: BoolProperty(
        name="Prompt Caching (Claude)",
        description="Cache the conversation prefix to cut cost on follow-up messages",
        default=True,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )

    build_mode: EnumProperty(
        name="Build With",
        items=(
            ('SCRIPT', "Plain scripts (default)", "Create and edit meshes, modifiers and materials with plain scripts"),
            ('NODES', "Geometry Nodes",
             "Prefer procedural Geometry Nodes setups with adjustable inputs for parametric or repeated structures"),
        ),
        default='SCRIPT',
    )

    session_mode: EnumProperty(
        name="Session Memory",
        # Fixed numbers: saved preferences store the number, so new modes must not shift the old ones.
        items=(
            ('NONE', "No memory", "Every message starts from scratch: the model sees only your message, the "
                                  "current scene and your project notes. Nothing from earlier messages is sent. "
                                  "Takes effect on your next message", 'NONE', 3),
            ('FRESH', "Recap of last 2 messages", "Every message starts a new model session, plus a short recap of "
                                                 "your last 2 messages and answers and recent scene changes "
                                                 "(cheapest way to keep follow-ups like 'make it red' working). "
                                                 "Takes effect on your next message", 'NONE', 0),
            ('RUN', "Remember while Blender is open", "Keep context for follow-ups until Blender closes; "
                                                       "nothing is saved to disk. Takes effect on your next message",
             'NONE', 1),
            ('REMEMBER', "Remember per .blend (default)", "Each saved .blend keeps its own conversation, so it "
                                                         "resumes when you reopen the file. Unsaved files stay "
                                                         "temporary until saved. Takes effect on your next message",
             'NONE', 2),
        ),
        default='REMEMBER',
    )
    context_warn_tokens: IntProperty(
        name="Long Chat Limit",
        description="When the model's context grows past this many tokens (or 60% of the model's window, whichever "
                    "is lower), the next message starts a fresh model session seeded with a summary",
        default=150000, min=10000, max=1000000,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    auto_compact: BoolProperty(
        name="Auto-Summarize Long Chats",
        description="Start a fresh model session with a recap once the Long Chat Limit is reached (keeps replies "
                    "fast and usage low). Off: only warn",
        default=True,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    max_chat_turns: IntProperty(
        name="Turns Kept in Panel",
        description="Older turns are moved to the archive (still in Transcript) so the panel and session file stay "
                    "small",
        default=100, min=1, max=1000,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    scene_context: BoolProperty(
        name="Send Scene Context",
        description="Send a few lines with each message: active object, selection and what the assistant changed "
                    "recently. Lets 'make it red' find the right object without extra tool calls",
        default=True,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    retry_after_login: BoolProperty(
        name="Resend After Login",
        description="After a login error, wait for you to sign in and then resend the message automatically",
        default=True,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    codex_lean: BoolProperty(
        name="Lean Codex",
        description="Turn off Codex features Blender Chat never uses (apps, plugins, browser, its own shell...). "
                    "Roughly halves the time per message and trims the prompt",
        default=True,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    defaults_version: IntProperty(default=0, options={'HIDDEN'})

    # Keys and CLI
    anthropic_api_key: StringProperty(name="Anthropic API Key", subtype='PASSWORD')
    openai_api_key: StringProperty(name="OpenAI API Key", subtype='PASSWORD')
    cli_path_claude: StringProperty(name="claude CLI", description="Leave empty to find it on PATH", subtype='FILE_PATH')
    cli_path_codex: StringProperty(name="codex CLI", description="Leave empty to find it on PATH", subtype='FILE_PATH')

    # Tools
    tool_toggles: CollectionProperty(type=ToolToggle)
    use_mcp: BoolProperty(
        name="Use MCP Server",
        description="Discover extra tools from an MCP server (such as the Blender Lab MCP server over HTTP)",
        default=True,
        update=_on_mcp_changed,
    )
    mcp_url: StringProperty(name="MCP URL", default="http://127.0.0.1:8000/", update=_on_mcp_changed)
    script_backend: EnumProperty(
        name="Run Scripts With",
        items=(
            ('LOCAL', "This add-on (main thread)", "Run generated code directly inside Blender"),
            ('MCP', "MCP server", "Send generated code to the MCP server's execute_blender_code tool"),
        ),
        default='LOCAL',
    )
    ask_before_run: BoolProperty(
        name="Ask Before Running",
        description="Show an Approve / Reject card before any tool that can modify the scene",
        default=True,
    )
    send_images: BoolProperty(
        name="Send Images to Model",
        description="Send images to the model: your attachments and screenshots taken by tools (images cost many "
                    "tokens). Off: attaching is disabled and tool screenshots are replaced by a short note",
        default=True,
    )

    # Image attachments
    image_max_dim: IntProperty(
        name="Image Max Size",
        description="Attached images are shrunk so their longest side is at most this many pixels "
                    "(bigger images cost more tokens; about width x height / 750 tokens each)",
        default=1568, min=256, max=4096,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    max_images: IntProperty(name="Max Images per Message", default=4, min=1, max=10, options={'HIDDEN'})  # partially deprecated: see HIDDEN_SETTINGS

    docs_path: StringProperty(
        name="Docs Folder",
        description="Folder that contains Blender's manual/ and api/ docs. Leave empty to find the Blender MCP "
                    "extension's copy automatically",
        subtype='DIR_PATH',
    )

    # Loop limits
    max_steps: IntProperty(name="Max Tool Steps per Message", default=12, min=1, max=50, options={'HIDDEN'})  # partially deprecated: see HIDDEN_SETTINGS
    history_turns: IntProperty(
        name="History Turns Sent",
        description="How many recent turns the model remembers. Past this, older turns are dropped (API) or the model "
                    "session restarts from a recap of the last turns (Login/CLI). The panel keeps every turn: see "
                    "Turns Kept in Panel",
        default=20, min=1, max=200,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    max_tool_chars: IntProperty(name="Max Tool Output Characters", default=8000, min=500, max=100000, options={'HIDDEN'})  # partially deprecated: see HIDDEN_SETTINGS
    steps_collapsed: BoolProperty(
        name="Collapse Steps", description="Fold tool calls and intermediate messages once a turn is finished",
        default=True,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    max_text_lines: IntProperty(
        name="Max Lines per Message", description="Longer replies get a Show more button", default=30, min=5, max=500,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )
    max_code_lines: IntProperty(
        name="Max Script Lines in Chat",
        description="Scripts and code blocks show at most this many lines in the chat; the rest opens in a Text Editor "
                    "with Open in Text Editor",
        default=8, min=2, max=200,
        options={'HIDDEN'},  # partially deprecated: see HIDDEN_SETTINGS
    )

    def draw(self, context):
        del context
        layout = self.layout
        col = layout.column()
        col.prop(self, "anthropic_api_key")
        col.prop(self, "openai_api_key")
        col.label(text="Keys are stored in your Blender user preferences, not in .blend files.", icon='INFO')
        col.separator()
        col.prop(self, "cli_path_claude")
        col.prop(self, "cli_path_codex")
        layout.label(text="Provider, model, effort and tools are in the Chat sidebar panel (Advanced).")


def get_prefs(context=None):
    context = context or bpy.context
    addon = context.preferences.addons.get(__package__)
    return addon.preferences if addon else None


def _key(pref_value, *env_names):
    if pref_value:
        return pref_value
    for env in env_names:
        value = os.environ.get(env)
        if value:
            return value
    return ""


def resolved_model(prefs):
    """The model id to send ("latest" resolved to the newest Codex model)."""
    if prefs.model_id == 'CUSTOM':
        return prefs.custom_model.strip()
    return providers.resolve_model(prefs.provider, prefs.model_id or "latest")


def effective_effort(prefs):
    """``(effort to send, note)``: clamps to what the chosen model supports; note explains any change."""
    supported = providers.supported_efforts(prefs.provider, resolved_model(prefs))
    effort = prefs.effort
    if prefs.provider == "CLAUDE" and effort == "ultra":
        effort = "max"
    used = providers.codex_models.clamp_effort(effort, supported)
    note = ""
    if used != prefs.effort:
        note = "{:s} not supported by this model; using {:s}".format(
            _EFFORT_LABELS.get(prefs.effort, prefs.effort), _EFFORT_LABELS.get(used, used))
    return used, note


def compact_threshold(prefs):
    """Token count at which a long chat is summarized into a fresh model session."""
    window = providers.context_window(prefs.provider, resolved_model(prefs))
    limit = prefs.context_warn_tokens
    if window:
        limit = min(limit, int(window * 0.6))
    return limit


def apply_new_defaults(prefs):
    """One-time moves to new defaults: 0.2 (Codex, latest model, memory per .blend), 0.2.1 (hidden settings reset)."""
    if prefs.defaults_version >= DEFAULTS_VERSION:
        return False
    if prefs.defaults_version < 2:
        prefs.provider = 'CODEX'
        prefs.model_id = 'latest'
        prefs.transport = 'CLI'
        prefs.session_mode = 'REMEMBER'
    if prefs.defaults_version < 3:
        # A value changed while these were visible must not keep acting where it can no longer be seen.
        for name in HIDDEN_SETTINGS:
            prefs.property_unset(name)
    prefs.defaults_version = DEFAULTS_VERSION
    return True


# -----------------------------------------------------------------------------
# Tool toggles

def sync_tool_toggles(prefs):
    """Make sure every known tool has a toggle entry (new tools default to the Standard preset)."""
    known = {t.name: t for t in prefs.tool_toggles}
    for spec in tools.all_tools():
        if spec.name not in known:
            item = prefs.tool_toggles.add()
            item.name = spec.name
            item.enabled = tools.preset_enabled("STANDARD", spec)


def apply_preset(prefs, preset):
    sync_tool_toggles(prefs)
    by_name = {t.name: t for t in prefs.tool_toggles}
    for spec in tools.all_tools():
        by_name[spec.name].enabled = tools.preset_enabled(preset, spec)


def enabled_specs(prefs):
    sync_tool_toggles(prefs)
    on = {t.name for t in prefs.tool_toggles if t.enabled}
    # MCP server tools are never offered while Use MCP Server is off, even before the cached list is cleared.
    return [spec for spec in tools.all_tools() if spec.name in on and (prefs.use_mcp or spec.source != "mcp")]


# -----------------------------------------------------------------------------

def snapshot_settings(prefs):
    """Plain-dict copy of everything the worker thread needs (never pass bpy data to threads)."""
    return {
        "provider": prefs.provider,
        "transport": prefs.transport,
        "model": resolved_model(prefs),
        "effort": effective_effort(prefs)[0],
        "max_tokens": prefs.max_tokens,
        "adaptive_thinking": prefs.adaptive_thinking,
        "prompt_caching": prefs.prompt_caching,
        "anthropic_key": _key(prefs.anthropic_api_key, "ANTHROPIC_API_KEY"),
        "openai_key": _key(prefs.openai_api_key, "OPENAI_API_KEY"),
        "cli_path_claude": bpy.path.abspath(prefs.cli_path_claude) if prefs.cli_path_claude else "",
        "cli_path_codex": bpy.path.abspath(prefs.cli_path_codex) if prefs.cli_path_codex else "",
        "mcp_url": prefs.mcp_url if prefs.use_mcp else "",
        # Sending scripts to the MCP server only makes sense while it is in use; otherwise run them here.
        "script_backend": prefs.script_backend if prefs.use_mcp else 'LOCAL',
        "ask_before_run": prefs.ask_before_run,
        "send_images": prefs.send_images,
        "docs_path": bpy.path.abspath(prefs.docs_path) if prefs.docs_path else "",
        "build_mode": prefs.build_mode,
        "session_mode": prefs.session_mode,
        "max_steps": prefs.max_steps,
        "history_turns": prefs.history_turns,
        "max_tool_chars": prefs.max_tool_chars,
        "compact_tokens": compact_threshold(prefs) if prefs.auto_compact else 0,
        "max_chat_turns": prefs.max_chat_turns,
        "scene_context": prefs.scene_context,
        "codex_lean": prefs.codex_lean,
        "blender_version": bpy.app.version_string,
    }


classes = (ToolToggle, ChatPreferences)
