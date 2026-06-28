#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
SOURCE_DIR="$(cd -- "$SCRIPT_DIR/.." && pwd)"
SOURCE_SKILL="$SOURCE_DIR/codex-skill/bili-insight/SKILL.md"
CODEX_HOME_DIR="${CODEX_HOME:-$HOME/.codex}"
TARGET_DIR="$CODEX_HOME_DIR/skills/bili-insight"

if [[ ! -f "$SOURCE_SKILL" ]]; then
  printf 'Could not find bundled skill at %s\n' "$SOURCE_SKILL" >&2
  exit 1
fi

case "$TARGET_DIR" in
  *$'\n'*|*$'\r'*)
    printf 'Target path must not contain newline characters.\n' >&2
    exit 2
    ;;
esac

mkdir -p "$TARGET_DIR"
cp "$SOURCE_SKILL" "$TARGET_DIR/SKILL.md"
printf 'Installed bili-insight Codex skill to %s\n' "$TARGET_DIR"
