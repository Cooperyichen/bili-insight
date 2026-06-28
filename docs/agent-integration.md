# Agent Integration

`bili-insight` exposes two agent-friendly surfaces:

- CLI commands that behave like function calls by printing one JSON object per invocation.
- A stdio MCP server with read-only tools for already indexed videos.

The MCP server is the preferred read-only interface. Use the CLI for ingestion, export, diagnostics, or when MCP is not configured.

## CLI as Function Calls

Run commands from the project environment, installed virtualenv, or Docker Compose app container. Always include `--json` for read operations.

```bash
bili-insight ingest 'https://www.bilibili.com/video/BV...?p=2' --json
bili-insight status VIDEO_ID --json
bili-insight search VIDEO_ID 'query' --json
bili-insight segment VIDEO_ID --from 10 --to 20 --json
bili-insight frame VIDEO_ID --at 15 --json
bili-insight export VIDEO_ID --format markdown --output evidence.md
bili-insight export VIDEO_ID --format bundle --output evidence.zip
```

Docker Compose equivalent:

```bash
docker compose exec app bili-insight status VIDEO_ID --json
```

Success results have `"ok": true`. Failures print the standard failure object and exit nonzero:

```json
{"ok":false,"error":{"code":"not_found","message":"Video V was not found","details":{},"retryable":false}}
```

Treat nonzero exit plus parseable failure JSON as a handled tool error. Treat non-JSON output as an execution/environment failure.

### `ingest`

Use only for public `bilibili.com/video/...` or `b23.tv/...` URLs. The URL's `p` query part selects the video part; part 1 is the default.

Expected successful result:

```json
{"ok":true,"schema_version":1,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","selected_part":2,"title":"...","duration":123.4,"status":"complete","stage":"complete","progress":1.0,"transcript_provenance":"creator_subtitle","created_at":"...","updated_at":"...","error":null,"task_history":[]}
```

Completed ingests are idempotent. Failed or running manifests retain task history and may be retried.

### `status`

Use before search or evidence extraction.

Expected successful result:

```json
{"ok":true,"schema_version":1,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","selected_part":2,"title":"...","duration":123.4,"status":"complete","stage":"complete","progress":1.0,"transcript_provenance":"creator_subtitle","created_at":"...","updated_at":"...","error":null,"task_history":[]}
```

Only continue with `search`, `segment`, `frame`, or `export` when `"status"` is `"complete"`.

### `search`

Use for concepts, names, claims, and Chinese substrings.

Expected successful result:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","query":"term","results":[{"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","start":11.2,"end":14.7,"text":"exact subtitle or ASR text","provenance":"creator_subtitle","transcript_provenance":"creator_subtitle","frame_path":"/abs/path/frames/000011.000.jpg","score":-1.2}]}
```

`results` may be empty. `score` is the SQLite FTS rank; lower values are better for FTS results. Short-query fallback results use `0.0`.

### `segment`

Use to collect context around timestamps. The range must satisfy `0 <= from < to`.

Expected successful result:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","from":10.0,"to":20.0,"segments":[{"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","start":11.2,"end":14.7,"text":"exact subtitle or ASR text","provenance":"creator_subtitle","transcript_provenance":"creator_subtitle","language":"zh-CN","frame_path":"/abs/path/frames/000011.000.jpg"}]}
```

Quote `text` exactly. Include `start`, `end`, `source_url`, and transcript provenance in evidence notes.

### `frame`

Use when visual evidence matters. The command returns the nearest extracted frame, not necessarily a frame at the exact requested time.

Expected successful result:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","requested_at":15.0,"timestamp":14.9,"exact_text":"nearby exact text","transcript_provenance":"creator_subtitle","frame_path":"/abs/path/frames/000014.900.jpg"}
```

Inspect `frame_path` before making visual claims. Use `exact_text` only as nearby transcript context.

### `export`

Use for durable handoff. `markdown` creates a readable evidence note; `bundle` creates a zip containing durable artifacts.

Expected successful result:

```json
{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","format":"markdown","path":"/abs/path/evidence.md"}
```

Bundle exports include `manifest.json`, `transcript.jsonl`, `transcript.vtt`, `overview.md`, `search.sqlite3`, and `frames/*.jpg` when present. Temporary media is not included.

## MCP Usage

`bili-insight-mcp` is a stdio MCP server. It exposes only read-only tools:

- `status`
- `search`
- `segment`
- `frame`

It cannot ingest, export, or delete. Configure `BILI_INSIGHT_DATA_DIR` if needed:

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

Tool call example:

```json
{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"search","arguments":{"video_id":"BV..._p2","query":"term"}}}
```

Successful MCP tool calls return the bili-insight result twice: parsed in `structuredContent` and serialized in `content[0].text`.

```json
{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"{\"ok\":true,\"video_id\":\"BV..._p2\",\"source_url\":\"https://www.bilibili.com/video/BV...?p=2\",\"query\":\"term\",\"results\":[]}"}],"structuredContent":{"ok":true,"video_id":"BV..._p2","source_url":"https://www.bilibili.com/video/BV...?p=2","query":"term","results":[]}}}
```

Handled tool failures are successful JSON-RPC responses with `isError: true`; parse `content[0].text` for the bili-insight failure object.

```json
{"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"{\"ok\": false, \"error\": {\"code\": \"not_found\", \"message\": \"Video V was not found\", \"details\": {}, \"retryable\": false}}"}],"isError":true}}
```

Malformed JSON-RPC requests use standard JSON-RPC error objects such as `-32700`, `-32600`, `-32601`, or `-32602`.

## Evidence Rules

Preserve transcript quotes exactly. Always carry the `source_url`, timestamp range, and provenance alongside quoted text. For frame evidence, cite the returned absolute `frame_path` and nearest extracted `timestamp`, and inspect the image before describing it.
