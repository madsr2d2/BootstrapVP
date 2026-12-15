#!/usr/bin/env sh
# Install canary CLI and agent skills (works on macOS and Linux).
#
#   curl -fsSL https://raw.githubusercontent.com/madsr2d2/canary/main/install.sh | sh
#
# Optional environment variables:
#   CANARY_HOME        Where to clone canary (default: ~/.local/share/canary)
#   CANARY_REPO        Git repository URL (default: https://github.com/madsr2d2/canary.git)
#   CANARY_REF         Branch or tag to install (default: main)
#   CANARY_SKIP_SKILLS Set to 1 to skip linking skills into ~/.agents/skills and ~/.claude/skills

set -eu

REPO="${CANARY_REPO:-https://github.com/madsr2d2/canary.git}"
REF="${CANARY_REF:-main}"
CANARY_HOME="${CANARY_HOME:-$HOME/.local/share/canary}"

info() { printf '\033[1;34m==>\033[0m %s\n' "$1"; }
warn() { printf '\033[1;33mwarn:\033[0m %s\n' "$1" >&2; }
die()  { printf '\033[1;31merror:\033[0m %s\n' "$1" >&2; exit 1; }

need_cmd() {
    command -v "$1" >/dev/null 2>&1 || die "required command not found: $1"
}

need_cmd git
need_cmd curl

# 1. Ensure uv is installed (manages Python 3.12 and isolated tool environment).
if ! command -v uv >/dev/null 2>&1; then
    info "Installing uv (Python package & tool manager)..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$HOME/.cargo/bin:$PATH"
fi
need_cmd uv

# 2. Clone or update canary checkout.
if [ -d "$CANARY_HOME/.git" ]; then
    info "Updating canary in $CANARY_HOME ($REF)..."
    git -C "$CANARY_HOME" fetch --quiet origin "$REF"
    git -C "$CANARY_HOME" checkout --quiet "$REF"
    git -C "$CANARY_HOME" pull --ff-only --quiet origin "$REF" || warn "Could not fast-forward $CANARY_HOME; using local checkout."
else
    info "Cloning canary into $CANARY_HOME..."
    mkdir -p "$(dirname "$CANARY_HOME")"
    git clone --quiet --branch "$REF" "$REPO" "$CANARY_HOME"
fi

# 3. Install canary CLI tools onto PATH via uv (auto-fetches Python 3.12 if needed).
info "Installing canary CLI (Python 3.12 via uv)..."
uv tool install --python 3.12 --force --editable "$CANARY_HOME"

# 4. Link agent skills for Antigravity (agy), Claude Code, OpenCode, etc.
if [ "${CANARY_SKIP_SKILLS:-0}" != "1" ]; then
    for target in "$HOME/.agents/skills" "$HOME/.claude/skills"; do
        mkdir -p "$target"
        ln -sfn "$CANARY_HOME/skills/canary" "$target/canary"
        ln -sfn "$CANARY_HOME/skills/canary-derive" "$target/canary-derive"
    done
    info "Linked skills (canary, canary-derive) into ~/.agents/skills and ~/.claude/skills"
fi

echo ""
printf '\033[1;32m✓ canary installed successfully!\033[0m\n'
echo ""
echo "Make sure ~/.local/bin is on your PATH, then try:"
echo "  canary --help"
echo "  canary status"
echo ""
echo "Or open your coding agent (agy, claude, opencode) in a project directory and ask:"
echo '  "Use the canary skill to onboard my-spec.pdf"'
echo ""
echo "Checkout & skill scripts live at: $CANARY_HOME"
