# bili-insight

`bili-insight` is a local FastAPI web UI and Typer CLI for indexing public Bilibili and YouTube videos. It prefers creator subtitles, falls back to automatic captions, and finally transcribes audio. It stores an exact timestamped transcript, perceptually deduplicated scene/interval frames, an overview, and an SQLite FTS5 index. CLI series commands can discover public playlists/collections and then ingest each item through the same single-video pipeline.

It intentionally supports only public `https://bilibili.com/video/...`, `https://b23.tv/...`, `https://www.youtube.com/watch?v=...`, `https://m.youtube.com/watch?v=...`, `https://youtu.be/...`, and `https://www.youtube.com/shorts/...` video links, plus explicit public YouTube playlist URLs for series discovery. It never uses cookies, credentials, private IP targets, arbitrary extractors, login-only content, member-only content, private videos, age-restricted content, region workarounds, comments, danmaku, live chat, or live streams.

## Docker Compose deployment (recommended)

Docker Compose is the primary deployment path. It keeps Python, ffmpeg, yt-dlp, and faster-whisper inside a non-root container while exposing the UI only on the host loopback interface.

Prerequisites are Docker Engine and the Compose plugin. This project does not require host Python, uv, ffmpeg, or model packages when deployed this way.

```bash
git clone <your-repository-url> bili-insight
cd bili-insight
docker compose build --pull
docker compose up -d
docker compose ps
```

Open `http://127.0.0.1:8765`. The first ASR ingestion downloads the configured faster-whisper model into the persistent model volume. Application data, models, and runtime caches use separate named volumes:

```text
bili-insight_bili-data    -> /data
bili-insight_bili-models  -> /models
bili-insight_bili-cache   -> /cache
```

The production container uses Python 3.12 slim, ffmpeg, yt-dlp, and faster-whisper CPU INT8. It runs as UID/GID 10001 with a read-only root filesystem, no Linux capabilities, `no-new-privileges`, a bounded tmpfs, and an init process. Compose limits it to four CPUs, 10 GiB memory, and 512 processes, leaving capacity for the 15 GiB host. Adjust `cpus` or `mem_limit` in a local `compose.override.yaml` if this ThinkPad has fewer CPU threads or other heavy workloads.

Diagnostics:

```bash
curl --fail http://127.0.0.1:8765/healthz
docker compose ps
docker compose logs --tail=200 app
docker compose exec app bili-insight doctor --json
docker compose exec app ffmpeg -version
docker compose exec app yt-dlp --version
```

The healthcheck verifies that the data, model, cache, and temporary-work mounts are writable by the non-root process. To run the offline suite in an isolated build stage:

```bash
docker build --target test -t bili-insight:test .
docker run --rm --read-only --user 10001:10001 --cap-drop ALL \
  --security-opt no-new-privileges --tmpfs /tmp:rw,noexec,nosuid,nodev,size=2g \
  bili-insight:test
```

Upgrade without deleting indexed data or downloaded models:

```bash
git pull --ff-only
docker compose build --pull
docker compose up -d --remove-orphans
```

Named volumes are not removed by `docker compose down`. Do not run `docker compose down -v` unless permanent deletion of all indexes, transcripts, frames, and downloaded models is intended.

The image must listen on `0.0.0.0` inside its private network namespace for Docker port publishing to work. `BILI_INSIGHT_ALLOW_NON_LOOPBACK=1` enables that container-only behavior; Compose still publishes exclusively as `127.0.0.1:8765:8765`. Do not replace that mapping with `8765:8765` on an untrusted host.

## Native Ubuntu installer (optional fallback)

If Docker is unavailable, the one-shot installer checks or installs ffmpeg and uv, uses uv to install Python 3.12 when needed, creates a uv environment with the default CPU ASR backend, installs the bundled Codex skill, then enables a user service on `127.0.0.1:8765`:

```bash
git clone <your-repository-url> bili-insight
cd bili-insight
./scripts/install-ubuntu.sh
```

Review the script before running it: it uses `sudo apt-get` only when required system tools are missing, downloads uv from its official installer, and runs `systemctl --user`. The application itself should run unprivileged. For a manual development setup:

```bash
uv python install 3.12
uv sync --extra test
uv run bili-insight doctor --json
uv run bili-insight serve
```

The default local ASR is `faster-whisper` on CPU with INT8 and model `small`. The first ASR use downloads that model. Configure another future-compatible backend through the `TranscriptionBackend` interface. OpenAI transcription is optional:

```bash
uv sync --extra openai
export BILI_INSIGHT_ASR_BACKEND=openai
export OPENAI_API_KEY=...
```

OpenAI sends extracted audio to an external service; the default local backend does not.

## Remote access

The service rejects non-loopback bind addresses. Use SSH forwarding rather than exposing it:

```bash
ssh -L 8765:127.0.0.1:8765 user@ubuntu-host
```

Then open `http://127.0.0.1:8765` locally. This works with either Compose or the native service.

The HTTP layer also rejects non-loopback Host headers and cross-origin state-changing requests to reduce DNS-rebinding and browser-CSRF risk.

## CLI

```bash
bili-insight serve --host 127.0.0.1 --port 8765
bili-insight ingest 'https://www.bilibili.com/video/BV…?p=2' --json
bili-insight ingest 'https://www.youtube.com/watch?v=VIDEO_ID' --json
bili-insight status VIDEO_ID --json
bili-insight search VIDEO_ID 'query' --json
bili-insight segment VIDEO_ID --from 12.5 --to 40 --json
bili-insight frame VIDEO_ID --at 25 --json
bili-insight export VIDEO_ID --format markdown
bili-insight export VIDEO_ID --format bundle
bili-insight series discover 'https://www.youtube.com/playlist?list=PLAYLIST_ID' --json
bili-insight series discover 'https://www.youtube.com/watch?v=VIDEO_ID&list=PLAYLIST_ID' --json
bili-insight series discover 'https://www.youtube.com/watch?v=VIDEO_ID' --json
bili-insight series ingest URL --json --limit 20
bili-insight series status SERIES_ID --json
bili-insight series export SERIES_ID --format markdown
bili-insight series export SERIES_ID --format bundle
bili-insight doctor --json
```

For Bilibili, `ingest` selects only the URL's `p` part (part 1 by default). YouTube ingests always use part 1 and store IDs as `yt_<VIDEO_ID>`. Completed ingests are idempotent. Failed/running manifests retain stage history and may be retried; temporary media is deliberately re-created because it is always removed after either success or failure.

Series commands are CLI-first in this version. `series discover` supports explicit public YouTube playlists, YouTube watch URLs with `list=...`, and Bilibili collection/playlist metadata when `yt-dlp --flat-playlist` exposes entries. For a Bilibili single-video URL where the flat probe fails or returns no entries, it falls back to Bilibili's public HTTPS season APIs and records `discovery_method: "bilibili_season"` when a season is found. For an ordinary single video URL without a Bilibili season, `series discover` uses a conservative title-clue path for non-Bilibili inputs: it probes the video, derives deterministic title tokens such as a shared episode prefix, and only inspects the same creator/uploader listing when `yt-dlp` metadata exposes one. If no creator listing is available, it returns `no_series_found` rather than inventing a collection. `series ingest` defaults to `--limit 20`, deduplicates URLs in apparent order, and invokes the existing per-video ingest path for each item.

## JSON contracts

All failures use one shape and a nonzero CLI exit code or appropriate HTTP status:

```json
{"ok":false,"error":{"code":"url_not_allowed","message":"...","details":{},"retryable":false}}
```

Transcript-bearing results contain the stable video id, normalized source URL, numeric seconds, exact stored text, provenance, and an absolute frame path when available:

```json
{
  "ok": true,
  "video_id": "BV..._p2",
  "source_url": "https://www.bilibili.com/video/BV...?p=2",
  "from": 10.0,
  "to": 20.0,
  "segments": [{
    "video_id": "BV..._p2",
    "source_url": "https://www.bilibili.com/video/BV...?p=2",
    "start": 11.2,
    "end": 14.7,
    "text": "exact subtitle or ASR text",
    "provenance": "creator_subtitle",
    "transcript_provenance": "creator_subtitle",
    "language": "zh-CN",
    "frame_path": "/home/user/.local/share/bili-insight/BV..._p2/frames/000011.000.jpg"
  }]
}
```

Provenance values are `creator_subtitle`, `automatic_subtitle`, `asr:faster-whisper`, or `asr:openai`. Search results add an FTS rank. Frame results include `requested_at`, the nearest exact extracted `timestamp`, exact nearby transcript text, provenance, and `frame_path`. Status includes `status`, `stage`, `progress`, `platform`, limits-relevant duration, any structured error, and `task_history`. Older Bilibili manifests without `platform` load as `bilibili`. `POST /api/ingest` persists a queued task before returning HTTP 202 with its video ID and normalized source URL.

Series JSON results contain a stable `series` object and ordered `items`. Series manifests include `series_id`, `source_url`, `platform`, `discovery_method`, `title`, `item_count`, `limit`, timestamps, `status`, and any structured `error`. Items include `order`, `title`, `source_url`, `video_id` when ingested, `status`, and any structured `error`. The API remains single-video focused in this first version; series API endpoints are a follow-up.

## Storage and configuration

Data defaults to `$XDG_DATA_HOME/bili-insight`, otherwise `~/.local/share/bili-insight`. Override with `BILI_INSIGHT_DATA_DIR`. Every video directory contains:

```text
manifest.json
transcript.jsonl
transcript.vtt
frames/*.jpg
overview.md
search.sqlite3
```

Series artifacts live under `series/<series_id>/`:

```text
manifest.json
items.jsonl
overview.md
combined.md
```

`overview.md` is a table of contents with per-video overview paths when available. `combined.md` concatenates readable per-video markdown in series order with headings and source URLs. Series bundle exports include the series artifacts and a JSON reference list for per-video artifacts; they do not copy temporary media.

Bundles contain only durable artifacts—never temporary media. Relevant environment variables:

| Variable | Default |
|---|---:|
| `BILI_INSIGHT_MAX_DURATION` | 14400 seconds |
| `BILI_INSIGHT_MAX_DISK_MB` | 10240 |
| `BILI_INSIGHT_WORK_DIR` | per-video `.work` directory under the data root |
| `BILI_INSIGHT_MAX_CONCURRENCY` | 1 |
| `BILI_INSIGHT_SUBPROCESS_TIMEOUT` | 1800 seconds |
| `BILI_INSIGHT_DOWNLOAD_TIMEOUT` | 1800 seconds |
| `BILI_INSIGHT_TRANSCRIPTION_TIMEOUT` | 3600 seconds |
| `BILI_INSIGHT_FRAME_INTERVAL` | 30 seconds |
| `BILI_INSIGHT_MAX_FRAMES` | 2000 |
| `BILI_INSIGHT_SCENE_THRESHOLD` | 0.35 |
| `BILI_INSIGHT_ASR_BACKEND` | `faster-whisper` |
| `BILI_INSIGHT_WHISPER_MODEL` | `small` |

## Architecture

`bili-insight` is a local-first Python application. The deployment boundary is the host or container: the web server listens on loopback, persistent data stays on local disk or Docker volumes, and only video metadata/media fetches plus optional OpenAI transcription leave the machine.

```text
Browser UI/API      CLI commands        stdio MCP tools
      |                 |                    |
      +-----------------+--------------------+
                        |
              bili_insight service layer
                        |
URL gate -> ingest pipeline -> storage artifacts -> search/read/export
                        |
        yt-dlp, ffmpeg, faster-whisper/OpenAI
```

| Area | Main files | Responsibility |
|---|---|---|
| Web/API | `src/bili_insight/api.py`, `templates/`, `static/` | FastAPI app, HTML UI, JSON endpoints, background ingest tasks |
| CLI | `src/bili_insight/cli.py` | `serve`, `ingest`, `status`, `search`, `segment`, `frame`, `export`, `series ...`, and `doctor` commands |
| MCP | `src/bili_insight/mcp.py` | Read-only stdio tools for agent access to existing indexes |
| Ingest | `src/bili_insight/pipeline.py`, `subtitles.py`, `transcription.py`, `frames.py`, `process.py` | URL normalization/probing, media download, subtitle/ASR selection, frame extraction, subprocess isolation |
| Storage | `src/bili_insight/storage.py`, `models.py`, `config.py` | Manifests, transcript files, frame paths, FTS5 index, settings and limits |

All single-video user-facing surfaces share the same service, storage, URL validation, and ingest pipeline. The pipeline is: normalize and probe -> reject restricted or over-limit media -> persist a queued manifest -> download the selected Bilibili part or YouTube video -> try creator tracks, automatic tracks, then ASR -> extract interval and scene-change frame candidates -> apply global perceptual dHash deduplication -> persist staged JSONL, VTT, overview, manifest, and FTS artifacts. Manifest stages keep failures and retries inspectable. Series support is deliberately outside the video processing path: it discovers ordered video URLs with flat `yt-dlp` metadata, writes series artifacts, and calls the same per-video ingest behavior for each item.

Durable storage is one directory per video under `BILI_INSIGHT_DATA_DIR` and contains `manifest.json`, `transcript.jsonl`, `transcript.vtt`, `frames/*.jpg`, `overview.md`, and `search.sqlite3`. Temporary media lives under `BILI_INSIGHT_WORK_DIR` and is removed on success or failure. Docker Compose maps those boundaries to named volumes: `/data` for durable artifacts, `/models` for faster-whisper/Hugging Face model files, `/cache` for runtime caches, and a bounded tmpfs `/tmp` for work files.

The runtime boundary is intentionally narrow. Compose publishes `127.0.0.1:8765:8765` while the container process listens on `0.0.0.0` only inside Docker; native runs reject non-loopback bind addresses. The container runs as UID/GID 10001 with a read-only root filesystem, no Linux capabilities, `no-new-privileges`, a bounded tmpfs, CPU/memory/process limits, and a healthcheck that verifies writable mounts.

Safety controls are shared across web, CLI, and MCP reads. The URL gate canonicalizes a narrow HTTPS allowlist and validates Bilibili short-link redirects; YouTube watch, mobile watch, short-link, and Shorts URLs canonicalize to `https://www.youtube.com/watch?v=VIDEO_ID` for ordinary ingest. DNS must resolve only to globally routable addresses. Single-video `yt-dlp` calls receive only the canonical video URL with configuration ignored, playlists disabled, browser cookies disabled, and an age limit of zero. Series discovery uses flat playlist metadata or the Bilibili public season API fallback for single-video season discovery, never cookies or arbitrary page scraping. External programs receive argument arrays with `shell=False`, and timeouts kill the subprocess group. Duration, disk, frame-count, process, download, transcription, and concurrency limits are configurable. Per-video file locks prevent CLI and web workers from clobbering the same work directory. YouTube live, upcoming, past-live, age-restricted, private, member-only, login-only, and otherwise restricted extractor metadata is rejected before download.

The stdio MCP server (`bili-insight-mcp`) exposes only `status`, `search`, `segment`, and `frame`; it cannot ingest, export, or delete. The bundled Codex skill is under `codex-skill/bili-insight/`; install it with `./scripts/install-codex-skill.sh` or through the Ubuntu installer, which copies it to `${CODEX_HOME:-~/.codex}/skills/bili-insight`. Agent setup notes are in `docs/agent-integration.md`.

Example MCP configuration:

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

## Legal boundary

Only ingest material you are legally allowed to access and process. Copyright, privacy, contractual restrictions, platform terms, and local law still apply. The tool does not grant redistribution rights. It intentionally provides no login, cookie, DRM, geo-restriction, or access-control bypass. Delete an index from the UI/API when it should no longer be retained.

## Tests

Tests use local fixtures and mocks; they do not use live Bilibili, model downloads, ffmpeg, or network access:

```bash
uv run pytest
```

They cover URL/SSRF validation, Bilibili and YouTube URL normalization, subtitle precedence and parsing, FTS/storage, full mocked ingestion, cleanup on success and failure, structured subprocess errors, API, CLI, and MCP/CLI service consistency.
