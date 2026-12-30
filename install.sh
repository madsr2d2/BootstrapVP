#!/usr/bin/env sh
# Install BootstrapVP (bvp) CLI and agent skills (works on macOS and Linux).
#
#   curl -fsSL https://raw.githubusercontent.com/madsr2d2/BootstrapVP/main/install.sh | sh
#
# Optional environment variables:
#   BVP_HOME        Where to clone BootstrapVP (default: ~/.local/share/bvp)
#   BVP_REPO        Git repository URL (default: https://github.com/madsr2d2/BootstrapVP.git)
#   BVP_REF         Branch or tag to install (default: main)
#   BVP_SKIP_SKILLS Set to 1 to skip linking the skill and the OpenCode command

set -eu

REPO="${BVP_REPO:-https://github.com/madsr2d2/BootstrapVP.git}"
REF="${BVP_REF:-main}"
BVP_HOME="${BVP_HOME:-$HOME/.local/share/bvp}"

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

# 2. Clone or update BootstrapVP checkout.
if [ -d "$BVP_HOME/.git" ]; then
    info "Updating BootstrapVP in $BVP_HOME ($REF)..."
    git -C "$BVP_HOME" fetch --quiet --tags origin "$REF"
    git -C "$BVP_HOME" checkout --quiet "$REF"
    git -C "$BVP_HOME" pull --ff-only --quiet origin "$REF" || warn "Could not fast-forward $BVP_HOME; using local checkout."
else
    info "Cloning BootstrapVP into $BVP_HOME..."
    mkdir -p "$(dirname "$BVP_HOME")"
    git clone --quiet --branch "$REF" "$REPO" "$BVP_HOME"
fi

# 3. Install the bvp command onto PATH via uv (auto-fetches Python 3.12 if needed).
info "Installing bvp CLI (Python 3.12 via uv)..."
uv tool install --python 3.12 --force --editable "$BVP_HOME"

# 4. Link the agent skill for Antigravity (agy), Claude Code, OpenCode, etc.
if [ "${BVP_SKIP_SKILLS:-0}" != "1" ]; then
    for target in "$HOME/.agents/skills" "$HOME/.claude/skills" "$HOME/.gemini/config/skills"; do
        mkdir -p "$target"
        ln -sfn "$BVP_HOME/skills/bootstrap-pv" "$target/bootstrap-pv"
        for old in bvp bvp-derive; do  # linked by earlier versions
            if [ -L "$target/$old" ]; then rm "$target/$old"; fi
        done
    done
    # OpenCode lists commands under "/", not skills.
    commands="${XDG_CONFIG_HOME:-$HOME/.config}/opencode/commands"
    mkdir -p "$commands"
    ln -sfn "$BVP_HOME/opencode/bootstrap-pv.md" "$commands/bootstrap-pv.md"
    info "Linked the bootstrap-pv skill for your agents, and /bootstrap-pv for OpenCode"
fi

echo ""
printf '\033[1;32m✓ BootstrapVP (bvp) installed successfully!\033[0m\n'
echo ""
echo "Make sure ~/.local/bin is on your PATH, then try:"
echo "  bvp --help"
echo "  bvp status"
echo ""
echo "Or open your coding agent (agy, claude, gemini, opencode) in your RTL/project directory and run:"
echo "  /bootstrap-pv @my-standard.pdf"
echo ""
echo "The checkout is at: $BVP_HOME"
