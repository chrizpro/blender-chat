# Contributing

Thanks for your interest in improving Blender Chat! This is a small project,
so the process is lightweight.

## Ways to help

- **Bug reports** — the most valuable contribution right now. Use the bug report
  template and include your Blender version, provider (Codex/Claude, CLI/API)
  and what you typed versus what happened.
- **Feature requests** — open one before writing code; the design space
  (especially around safety and memory) has constraints that are easier to
  discuss first.
- **Pull requests** — small, focused PRs are easiest to review.
- **Documentation** — the user guide lives in `docs/` (VitePress) and is
  published to GitHub Pages automatically when it changes on `develop`.

## Development setup

1. Clone the repo and build the extension zip (see the README install section),
   or symlink/copy `blender_chat/` into Blender's extensions directory.
2. Offline tests run with plain Python, no Blender needed:

   ```
   python -I tests/test_offline.py
   ```

   The `tests/*_bpy.py` suites run inside real Blender (`bpy`); some of them
   spend live Codex turns, so check before running everything.
3. Docs: `cd docs && npm install && npm run dev`.

## Ground rules

- By contributing, you agree that your contributions are licensed under the
  project's license, **GPL-3.0-or-later**.
- Parts of the tool design follow the Blender Lab MCP add-on (GPL-3.0-or-later);
  keep the attribution in the README intact.
- Never commit API keys, tokens or chat transcripts containing personal data.
- This project follows the [Code of Conduct](CODE_OF_CONDUCT.md).
