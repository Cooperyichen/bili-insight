# Agent integration

`bili-insight` exposes already-ingested public Bilibili and YouTube videos through a read-only MCP server and a Codex skill. Agents should use these surfaces for inspection, not deletion. The CLI also has first-version series commands for public playlist/collection workflows.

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

## Series CLI workflow

Series support is CLI-first. Use it when a user explicitly wants to discover or ingest a public playlist, Bilibili collection exposed by `yt-dlp`, Bilibili single-video season exposed by the public season APIs, or a conservative same-uploader title-clue series:

```bash
bili-insight series discover URL --json
bili-insight series ingest URL --json --limit 20
bili-insight series status SERIES_ID --json
bili-insight series export SERIES_ID --format markdown
bili-insight series export SERIES_ID --format bundle
```

For Bilibili single-video URLs, `series discover` falls back to `https://api.bilibili.com/x/web-interface/view` and `https://api.bilibili.com/x/polymer/web-space/seasons_archives_list` when the flat `yt-dlp` probe fails or has no entries. A successful fallback uses `discovery_method: "bilibili_season"` and canonical `https://www.bilibili.com/video/<bvid>` item URLs.

`series ingest` calls the existing single-video ingest path for every discovered item. It does not add login, cookies, private/member-only media, comments, danmaku, live chat, or live stream support. If title-clue discovery cannot inspect a same-uploader listing exposed by `yt-dlp`, it returns `no_series_found`.

## Codex skill

Install the bundled skill from the repository root:

```bash
./scripts/install-codex-skill.sh
```

The installer copies `codex-skill/bili-insight/SKILL.md` to `${CODEX_HOME:-~/.codex}/skills/bili-insight/SKILL.md`.

## Platform notes

Bilibili IDs remain their extractor ID, with `_pN` appended for selected parts after part 1. YouTube IDs are stored as `yt_<VIDEO_ID>` and source URLs are canonicalized to `https://www.youtube.com/watch?v=VIDEO_ID`.

When responding from indexed evidence, agents should report the source URL, transcript provenance, exact timestamps, and the frame path/timestamp when visual evidence is used.
