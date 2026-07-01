#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
SOURCE_SKILL="$SOURCE_DIR/codex-skill/bili-insight/SKILL.md"
TARGET_DIR="${CODEX_HOME:-$HOME/.codex}/skills/bili-insight"

if [[ ! -f "$SOURCE_SKILL" ]]; then
  printf 'Missing bundled skill: %s\n' "$SOURCE_SKILL" >&2
  exit 1
fi

mkdir -p "$TARGET_DIR"
cp "$SOURCE_SKILL" "$TARGET_DIR/SKILL.md"
printf 'Installed bili-insight Codex skill to %s\n' "$TARGET_DIR"
