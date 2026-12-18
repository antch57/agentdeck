#!/usr/bin/env bash
# Remove AgentDeck's launcher link and, optionally, its desktop notifier.
#
# This never removes Homebrew packages, client profiles, workspaces, or state.
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: bash uninstall.sh [--remove-notifier] [--prefix DIR]

  --remove-notifier  Also remove ~/Applications/AgentDeck.app.
  --prefix DIR       Launcher directory (default: ~/bin).
EOF
}

remove_notifier=0
prefix="${HOME}/bin"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --remove-notifier) remove_notifier=1 ;;
    --prefix)
      [ "$#" -ge 2 ] || { echo "uninstall.sh: --prefix needs a directory" >&2; exit 2; }
      prefix="$2"
      shift
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "uninstall.sh: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

repo_dir="$(cd "$(dirname "$0")" && pwd -P)"
launcher="$repo_dir/bin/agentdeck"
link="$prefix/agentdeck"

if [ -L "$link" ] && [ "$(readlink "$link")" = "$launcher" ]; then
  rm "$link"
  echo "Removed launcher: $link"
elif [ -e "$link" ] || [ -L "$link" ]; then
  echo "Refusing to remove unrelated file: $link" >&2
  exit 1
else
  echo "Launcher not present: $link"
fi

if [ "$remove_notifier" -eq 1 ]; then
  app="${HOME}/Applications/AgentDeck.app"
  if [ -e "$app" ]; then
    rm -rf "$app"
    echo "Removed notifier: $app"
  else
    echo "Notifier not present: $app"
  fi
fi

echo "AgentDeck launcher uninstalled."
echo "The checkout, client profiles, client state, and shared dependencies were kept."
