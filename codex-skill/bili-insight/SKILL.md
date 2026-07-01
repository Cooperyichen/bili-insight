---
name: bili-insight
description: Query a local bili-insight transcript and frame index for public Bilibili and YouTube videos through its read-only MCP server or CLI; use CLI series commands only when explicitly requested.
---

# bili-insight

Use this skill when the user asks about an already-ingested public Bilibili or YouTube video.

1. Prefer the read-only MCP tools `status`, `search`, `segment`, and `frame`.
2. Obtain the exact `video_id`; call `status` before broad exploration.
3. Use `search` for exact concepts, then `segment` around relevant timestamps for context.
4. Use `frame` when visual evidence matters. Report the returned absolute path and exact timestamp.
5. Preserve transcript text exactly when quoting. Always state transcript provenance, platform when available, and source URL.
6. Never claim a frame shows something without inspecting it. Never attempt deletion, cookies, authentication, or restricted content through this skill.
7. For explicit public series work, use the CLI only: `series discover`, `series ingest`, `series status`, and `series export`. Bilibili single-video series discovery may fall back from `yt-dlp` flat metadata to Bilibili's public HTTPS season APIs and reports `discovery_method: "bilibili_season"` when successful. Series ingest reuses normal per-video ingest and does not support login-only, member-only, private, age-restricted, comments, danmaku, live chat, or live streams.

CLI fallback examples:

```bash
bili-insight status VIDEO_ID --json
bili-insight search VIDEO_ID 'query' --json
bili-insight segment VIDEO_ID --from 10 --to 30 --json
bili-insight frame VIDEO_ID --at 15 --json
bili-insight series discover URL --json
bili-insight series ingest URL --json --limit 20
bili-insight series status SERIES_ID --json
bili-insight series export SERIES_ID --format markdown
```

Configure MCP with command `bili-insight-mcp`; it uses `BILI_INSIGHT_DATA_DIR` or the XDG default.
