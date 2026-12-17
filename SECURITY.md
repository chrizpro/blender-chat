# Security Policy

## Reporting a Vulnerability

Please **do not open a public issue** for security problems.

Report vulnerabilities privately through GitHub: go to the repository's
**Security** tab and click **Report a vulnerability**. You can also reach the
maintainer through the contact details on [their GitHub profile](https://github.com/chrizpro).

You can expect an acknowledgement within a few days. If the report is confirmed,
a fix will be prepared before any public disclosure, and you will be credited in
the release notes unless you prefer to stay anonymous.

## Scope

Things that are in scope and very much worth reporting:

- Ways a chat response could run code or manipulate the scene **without** the
  Approve/Reject card or against the user's tool settings.
- Leaks of API keys, CLI credentials, chat transcripts or session data
  (for example through shared `.blend` files, logs or network traffic).
- The local MCP bridge accepting connections it should not.
- Prompt-injection handling that bypasses the destructive-operation blocklist.

Things to keep in mind about the threat model:

- Blender Chat executes AI-generated Python in Blender **with the user's
  approval**. This is guard rails, not a sandbox: a model that the user fully
  auto-approves can do anything Python can do. Reports about "the AI can run
  arbitrary code" are only in scope when that happens *without* the approval
  step or configured limits.
- API keys are stored in Blender's own preferences / your environment, never in
  `.blend` files or transcripts. If you find a counterexample, that is a bug —
  please report it.

## Supported Versions

Only the latest release receives security fixes.
