#!/usr/bin/env bash
set -euo pipefail

APP_DIR="${BILI_INSIGHT_APP_DIR:-$HOME/.local/share/bili-insight/app}"
DATA_DIR="${BILI_INSIGHT_DATA_DIR:-$HOME/.local/share/bili-insight/data}"
UNIT_DIR="$HOME/.config/systemd/user"

if ! command -v systemctl >/dev/null; then
  printf 'systemctl is required for the user service.\n' >&2
  exit 1
fi

if ! command -v ffmpeg >/dev/null || ! command -v ffprobe >/dev/null || ! command -v curl >/dev/null; then
  sudo apt-get update
  sudo apt-get install -y ffmpeg curl ca-certificates
fi
if ! command -v uv >/dev/null; then
  curl --proto '=https' --tlsv1.2 -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"
fi
if ! uv python find 3.12 >/dev/null 2>&1; then
  uv python install 3.12
fi

mkdir -p "$APP_DIR" "$DATA_DIR" "$UNIT_DIR"
chmod 700 "$DATA_DIR"
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
APP_DIR="$(cd -- "$APP_DIR" && pwd)"
DATA_DIR="$(cd -- "$DATA_DIR" && pwd)"
case "$APP_DIR$DATA_DIR" in
  *$'\n'*|*$'\r'*|*%*) printf 'Install paths must not contain newlines or %% characters.\n' >&2; exit 2 ;;
esac
if [[ "$APP_DIR" == "$SOURCE_DIR"/* || "$SOURCE_DIR" == "$APP_DIR"/* ]]; then
  printf 'BILI_INSIGHT_APP_DIR and the source checkout must not contain one another.\n' >&2
  exit 2
fi
if [[ "$DATA_DIR" == "$APP_DIR" || "$DATA_DIR" == "$APP_DIR"/* || "$APP_DIR" == "$DATA_DIR"/* ]]; then
  printf 'BILI_INSIGHT_DATA_DIR and BILI_INSIGHT_APP_DIR must not overlap.\n' >&2
  exit 2
fi
if [[ "$SOURCE_DIR" != "$APP_DIR" ]]; then
  tar -C "$SOURCE_DIR" --exclude=.git --exclude=.venv --exclude=__pycache__ --exclude=.pytest_cache -cf - . | tar -C "$APP_DIR" -xf -
fi
cd "$APP_DIR"
uv sync --python 3.12

cat >"$UNIT_DIR/bili-insight.service" <<EOF
[Unit]
Description=bili-insight local web UI
After=network-online.target

[Service]
Type=simple
WorkingDirectory="$APP_DIR"
Environment="BILI_INSIGHT_DATA_DIR=$DATA_DIR"
Environment="XDG_CACHE_HOME=$DATA_DIR/cache"
Environment="HF_HOME=$DATA_DIR/models"
Environment="PATH=$APP_DIR/.venv/bin:/usr/local/bin:/usr/bin:/bin"
ExecStart="$APP_DIR/.venv/bin/bili-insight" serve --host 127.0.0.1 --port 8765
Restart=on-failure
RestartSec=5
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ReadWritePaths="$DATA_DIR"
UMask=0077

[Install]
WantedBy=default.target
EOF

SKILL_DIR="${CODEX_HOME:-$HOME/.codex}/skills/bili-insight"
mkdir -p "$SKILL_DIR"
cp "$APP_DIR/codex-skill/bili-insight/SKILL.md" "$SKILL_DIR/SKILL.md"

systemctl --user daemon-reload
systemctl --user enable bili-insight.service
systemctl --user restart bili-insight.service
printf 'bili-insight is listening on http://127.0.0.1:8765\n'
