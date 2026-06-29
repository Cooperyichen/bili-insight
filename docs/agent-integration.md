# Agent integration

`bili-insight` exposes already-ingested public Bilibili and YouTube videos through a read-only MCP server and a Codex skill. Agents should use these surfaces for inspection, not ingestion or deletion.

## MCP server

Configure the stdio MCP server with the installed `bili-insight-mcp` command and the same data directory used by the web UI or CLI:

```json
{
  "mcpServers": {
    "bili-insight": {
      "command": "/home/user/.local/share/bili-insight/app/.venv/bin/bili-insight-mcp",
      "env": {"BILI_INSIGHT_DATA_DIR": "/home/user/.local/share/bili-insight/data"}
    }
  }
}
```

The MCP server exposes only `status`, `search`, `segment`, and `frame`. It does not ingest, export, delete, authenticate, use cookies, or bypass platform restrictions.

## Codex skill

Install the bundled skill from the repository root:

```bash
./scripts/install-codex-skill.sh
```

The installer copies `codex-skill/bili-insight/SKILL.md` to `${CODEX_HOME:-~/.codex}/skills/bili-insight/SKILL.md`.

## Platform notes

Bilibili IDs remain their extractor ID, with `_pN` appended for selected parts after part 1. YouTube IDs are stored as `yt_<VIDEO_ID>` and source URLs are canonicalized to `https://www.youtube.com/watch?v=VIDEO_ID`.

When responding from indexed evidence, agents should report the source URL, transcript provenance, exact timestamps, and the frame path/timestamp when visual evidence is used.
