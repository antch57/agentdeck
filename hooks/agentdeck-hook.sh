#!/usr/bin/env bash
set -euo pipefail

plugin_root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd -P)"
# Copilot's hook files pass --copilot; the Claude plugin (hooks/hooks.json) passes nothing.
exec python3 "$plugin_root/agentdeck.py" hook-auto "$@"
