# Live validation

Date: 2026-06-19 (America/Toronto)

## Sample selection

- URL: `https://www.bilibili.com/video/av114868162141203`
- Extracted ID: `1933368`
- Title: `PV 引爆变革的起点`
- Duration: `63.139` seconds
- Selection basis: this URL is a current test fixture in the upstream [yt-dlp Bilibili extractor](https://github.com/yt-dlp/yt-dlp/blob/master/yt_dlp/extractor/bilibili.py). Unlike restricted fixtures in the same test list, it has no login, supporter-only, or geographic restriction skip marker. A no-cookie metadata probe returned anonymous public audio/video formats and no subtitle tracks. Its short duration limits network, disk, and CPU usage while exercising the real ASR fallback.

No cookies, browser cookie import, login, membership, payment, geographic workaround, or access-control bypass was used.

## Model validation

The configured `small` faster-whisper model was initialized with `device=cpu` and `compute_type=int8` directly in the deployed container. This downloaded model files into the persistent `/models` volume without transcribing synthetic or invented audio.

- Initialization time: 22 seconds
- Persistent volume disk use after download: 486,315,192 bytes
- Model persistence: the same byte count remained after the production image and container were rebuilt and recreated

## Live ingestion

The deployed CLI performed the ingestion:

```sh
docker compose exec -T app bili-insight ingest \
  https://www.bilibili.com/video/av114868162141203 --json
```

- Successful final wall time: 14 seconds
- Persisted state: `complete`, progress `1.0`
- Transcript provenance: `asr:faster-whisper`
- Transcript segments: 17
- Perceptually deduplicated frames: 33
- Frame timestamp range: 0.000–48.000 seconds
- Temporary audio/video files after completion: 0

The first live run exposed an FFmpeg timestamp bug: image2 filenames used the input frame-rate time base while the application interpreted them as milliseconds. `-enc_time_base 1/1000` was added, a regression assertion was added, all tests passed, the production image was rebuilt, and the live ingest was repeated successfully.

## Artifact sizes

| Artifact | Bytes |
|---|---:|
| `manifest.json` | 977 |
| `transcript.jsonl` | 5,186 |
| `transcript.vtt` | 923 |
| `overview.md` | 675 |
| `search.sqlite3` | 24,576 |
| `frames/` files | 837,532 |
| Total durable file content | 869,869 |
| Markdown export | 1,593 |
| Bundle export | 829,862 |

## Contract verification

- Manifest title, duration, source URL, selected part, terminal state, task history, and ASR provenance verified.
- Every JSONL segment contains the video ID, exact recognized text, timestamps, source URL, provenance, and an existing absolute `/data/1933368/frames/...` path.
- WebVTT header, timestamps, and transcript content verified.
- Overview source, duration, provenance, timeline, and frame count verified.
- SQLite FTS5 contains 17 rows; searching `蝴蝶效应` returned exact text `蝴蝶效应了` at 27.4–28.4 seconds.
- Segment lookup from 27–36 seconds returned three matching segments.
- Frame lookup at 40 seconds returned the 40.167-second JPEG, exact transcript context, source URL, and ASR provenance.
- CLI Markdown and bundle exports were created, inspected, and removed from tmpfs. The bundle contained all five durable metadata/index files and all 33 frames.
- API list/detail/search/frame/Markdown/bundle endpoints passed. API detail returned 17 segments and 33 frames; the frame response was JPEG; the bundle contained 38 members.
- `/models` remained populated across container recreation. `/tmp/bili-insight` contained no files after both successful runs.
- The final production container remained healthy on `127.0.0.1:8765`.

## Regression and static checks

```text
Hardened Docker test target: 52 passed
Python source/test compile checks: passed
bash -n scripts/install-ubuntu.sh: passed
docker compose config --quiet: passed
git diff --check: passed
```
