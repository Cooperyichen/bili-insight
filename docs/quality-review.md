# Quality Review

Review date: 2026-06-28

## Findings

- The core tool boundaries are clear and worth preserving: CLI supports ingest/export, while MCP is read-only and limited to `status`, `search`, `segment`, and `frame`.
- JSON contracts are stable enough for agent use, but the previous skill file was too terse for an agent to reliably choose between MCP and CLI, understand exact result envelopes, or handle exports.
- Agent integration details were split between the README and implementation. There was no focused document describing CLI-as-function-call patterns, MCP result envelopes, or handled error expectations.
- The Ubuntu installer already copies the skill into `${CODEX_HOME:-~/.codex}/skills/bili-insight`, but there was no small standalone helper for installing only the skill from an existing checkout.
- No high-value code defect was found in the reviewed CLI, MCP, service, storage, or API paths that justified behavior changes in this pass.

## Changed

- Replaced `codex-skill/bili-insight/SKILL.md` with a fuller agent guide covering interface choice, evidence workflow, CLI fallback, MCP configuration, expected JSON shapes, and boundaries.
- Added `docs/agent-integration.md` with exact CLI and MCP usage patterns, expected success and error envelopes, and evidence-handling rules.
- Added `scripts/install-codex-skill.sh`, an opt-in helper that installs or updates the bundled Codex skill without running the application installer.
- Added this review report.

## Intentionally Not Changed

- Did not add ingest or export to the MCP server. Keeping MCP read-only preserves the current safety boundary; agents can use CLI for ingest/export when explicitly needed.
- Did not rewrite CLI output behavior or command names. Existing tests and docs already rely on the current JSON contracts.
- Did not alter ingestion, transcription, frame extraction, storage, or web UI behavior.
- Did not install anything into the user's home directory while reviewing. The new skill installer is available but was not run against `~/.codex`.
