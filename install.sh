#!/usr/bin/env bash
# Install AgentDeck's local launcher and its command-line prerequisites.
#
# This script only changes tools and the launcher link. It never creates or
# modifies a client profile, workspace, harness state, or client state. The one
# exception is an old AgentDeck Copilot hook file, which it removes (not with
# --check).
set -euo pipefail

usage() {
  cat <<'EOF'
Usage: ./install.sh [--check] [--no-notifier] [--prefix DIR]

  --check          Check prerequisites and the launcher link without changing anything
                   (it also leaves an old Copilot hook file alone).
  --no-notifier    Do not install terminal-notifier (osascript remains the fallback).
  --prefix DIR     Install the launcher in DIR (default: ~/bin).
EOF
}

check_only=0
install_notifier=1
prefix="${HOME}/bin"
while [ "$#" -gt 0 ]; do
  case "$1" in
    --check) check_only=1 ;;
    --no-notifier) install_notifier=0 ;;
    --prefix)
      [ "$#" -ge 2 ] || { echo "install.sh: --prefix needs a directory" >&2; exit 2; }
      prefix="$2"
      shift
      ;;
    -h|--help) usage; exit 0 ;;
    *) echo "install.sh: unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
  shift
done

repo_dir="$(cd "$(dirname "$0")" && pwd -P)"
launcher="$repo_dir/bin/agentdeck"
link="$prefix/agentdeck"
missing=()
optional_missing=()

say() { printf '  %s\n' "$*"; }
have() { command -v "$1" >/dev/null 2>&1; }

# Old AgentDeck versions wrote a Copilot hook file. Remove it only when it is a
# regular file that is AgentDeck's; a check changes nothing.
old_hook="${COPILOT_HOME:-$HOME/.copilot}/hooks/agentdeck.json"
if [ "$check_only" -eq 0 ] && [ -f "$old_hook" ] && [ ! -L "$old_hook" ] \
  && grep -q 'agentdeck\.py' "$old_hook" && grep -q 'hook-auto' "$old_hook"; then
  rm "$old_hook"
  echo "Removed old Copilot hook: $old_hook"
fi

if [ "$(uname -s)" != Darwin ]; then
  echo "AgentDeck currently supports macOS only (Darwin)." >&2
  exit 1
fi

if ! have brew; then
  if [ "$check_only" -eq 1 ]; then
    missing+=("Homebrew (https://brew.sh)")
  else
    echo "Homebrew is required and is not installed."
    echo "Install it from https://brew.sh, then rerun ./install.sh."
    exit 1
  fi
fi

brew_install() {
  local formula="$1"
  if brew list --formula "$formula" >/dev/null 2>&1; then
    say "$formula: already installed"
  elif [ "$check_only" -eq 1 ]; then
    missing+=("$formula (Homebrew formula)")
  else
    say "$formula: installing with Homebrew"
    brew install "$formula"
  fi
}

if have brew; then
  have python3 || brew_install python
  have git || brew_install git
  have tmux || brew_install tmux
  have gh || brew_install gh
  [ "$install_notifier" -eq 1 ] && brew_install terminal-notifier
fi

for tool in python3 git tmux gh; do
  if have "$tool"; then
    say "$tool: $(command -v "$tool")"
  else
    missing+=("$tool")
  fi
done

if have claude; then
  say "claude: $(command -v claude)"
else
  say "claude: not installed (required)"
fi

if [ "$check_only" -eq 1 ]; then
  if [ -L "$link" ] && [ "$(readlink "$link")" = "$launcher" ]; then
    say "launcher: $link -> $launcher"
  elif [ -e "$link" ]; then
    missing+=("$link (not the AgentDeck launcher)")
  else
    missing+=("$link (launcher link)")
  fi
else
  mkdir -p "$prefix"
  if [ -e "$link" ] || [ -L "$link" ]; then
    if [ ! -L "$link" ] || [ "$(readlink "$link")" != "$launcher" ]; then
      echo "Refusing to replace existing $link; move it aside and rerun." >&2
      exit 1
    fi
  else
    ln -s "$launcher" "$link"
  fi
  say "launcher: $link -> $launcher"
fi

if [ "${#missing[@]}" -gt 0 ]; then
  echo
  echo "Missing prerequisites:"
  printf '  - %s\n' "${missing[@]}"
  echo "Install the listed tools and rerun ./install.sh."
  exit 1
fi
if [ "${#optional_missing[@]}" -gt 0 ]; then
  echo
  echo "Optional:"
  printf '  - %s\n' "${optional_missing[@]}"
fi

echo
if [ "$check_only" -eq 1 ]; then
  echo "AgentDeck prerequisite check passed."
else
  echo "AgentDeck is installed."
  echo "Run: agentdeck              # list clients"
  echo "     agentdeck <client>     # open a client workspace"
  echo "     agentdeck update       # safely fetch updates and refresh the runtime"
  echo "If 'agentdeck' is not found, add $prefix to PATH:"
  echo "  export PATH=\"$prefix:\$PATH\""
fi
