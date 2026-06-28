---
name: bili-insight
description: Use local bili-insight indexes to search, inspect transcript segments, retrieve frame evidence, and export evidence from public Bilibili videos.
---

# bili-insight

Use this skill when a user asks for evidence from a public Bilibili video that is, or can be, indexed by the local `bili-insight` tool.

The tool stores local indexes only. It does not use cookies, credentials, browser sessions, private network targets, arbitrary extractors, DRM workarounds, or restricted-content bypasses.

## Choose the Interface

Prefer the MCP server for already indexed videos because it is read-only and returns structured JSON:

- `status`: inspect an indexed video's manifest.
- `search`: find transcript hits by text.
- `segment`: retrieve exact transcript text in a time range.
- `frame`: retrieve the nearest extracted frame and nearby transcript text.

Use the CLI when MCP is unavailable or when the user explicitly asks you to ingest or export:

```bash
bili-insight ingest 'https://www.bilibili.com/video/BV...?...' --json
bili-insight status VIDEO_ID --json
bili-insight search VIDEO_ID 'query' --json
bili-insight segment VIDEO_ID --from 10 --to 30 --json
bili-insight frame VIDEO_ID --at 15 --json
bili-insight export VIDEO_ID --format markdown --output evidence.md
bili-insight export VIDEO_ID --format bundle --output evidence.zip
```

If using Docker Compose, run CLI commands inside the app container:

```bash
docker compose exec app bili-insight status VIDEO_ID --json
```

## Evidence Workflow

1. Get the exact `video_id`. If the user only provided a public Bilibili URL and wants indexing, run `ingest --json` and use the returned `video_id`.
2. Call `status` before exploration. Continue only when `"status": "complete"`; if not complete, report the current `"stage"`, `"progress"`, and any structured `"error"`.
3. Use `search` for terms, names, claims, and Chinese substrings. Keep queries focused; if a query fails, simplify it rather than inventing evidence.
4. Use `segment` around promising timestamps for context. Preserve transcript text exactly when quoting.
5. Use `frame` when visual evidence matters. Report both `"timestamp"` and `"frame_path"`, then inspect the image before saying what it shows.
6. Use `export` only through the CLI. Markdown is best for a readable evidence note; bundle is best for durable artifacts.

Always state the `source_url`, transcript provenance, timestamps in seconds, and absolute frame paths used as evidence. Distinguish transcript evidence from visual evidence.

## Expected JSON Shapes

Successful CLI and MCP structured results contain `"ok": true`. CLI failures print this shape and exit nonzero:

```json
{"ok":false,"error":{"code":"not_found","message":"...","details":{},"retryable":false}}
```

`status` returns the manifest fields:

```json
{"ok":true,"schema_version":1,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","selected_part":2,"title":"...","duration":123.4,"status":"complete","stage":"complete","progress":1.0,"transcript_provenance":"creator_subtitle","created_at":"...","updated_at":"...","error":null,"task_history":[]}
```

`search` returns ranked transcript rows:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","query":"term","results":[{"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","start":11.2,"end":14.7,"text":"exact text","provenance":"creator_subtitle","transcript_provenance":"creator_subtitle","frame_path":"/abs/path/frames/000011.000.jpg","score":-1.2}]}
```

`segment` returns every overlapping transcript row:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","from":10.0,"to":20.0,"segments":[{"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","start":11.2,"end":14.7,"text":"exact text","provenance":"creator_subtitle","transcript_provenance":"creator_subtitle","language":"zh-CN","frame_path":"/abs/path/frames/000011.000.jpg"}]}
```

`frame` returns the nearest extracted frame:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","requested_at":15.0,"timestamp":14.9,"exact_text":"nearby exact text","transcript_provenance":"creator_subtitle","frame_path":"/abs/path/frames/000014.900.jpg"}
```

CLI `export` returns the created file path:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","format":"markdown","path":"/abs/path/evidence.md"}
```

## MCP Configuration

Configure the stdio MCP command as `bili-insight-mcp`. Set `BILI_INSIGHT_DATA_DIR` when the index is not in the default XDG data location.

```json
{
  "mcpServers": {
    "bili-insight": {
      "command": "bili-insight-mcp",
      "env": {
        "BILI_INSIGHT_DATA_DIR": "/home/user/.local/share/bili-insight/data"
      }
    }
  }
}
```

MCP `tools/call` responses put the same result object in `structuredContent` and as JSON text in `content[0].text`. Tool errors return `isError: true` with the bili-insight failure object as JSON text.

## Boundaries

Do not claim that a transcript proves what is visible in a frame. Do not claim that a frame shows something without inspecting it. Do not use this skill to bypass access controls, login requirements, geo restrictions, copyright limits, or platform restrictions.
