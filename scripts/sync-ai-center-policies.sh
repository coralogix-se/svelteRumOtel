#!/usr/bin/env bash
# Wrapper around sync-ai-center-policies.py for npm / deploy scripts.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
exec python3 "$ROOT/scripts/sync-ai-center-policies.py" "$@"
