#!/usr/bin/env bash
# lmux installer
# Run once: bash install.sh

set -e

INSTALL_DIR="$HOME/.config/lmux"
BIN_DIR="$HOME/.local/bin"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "==> Installing lmux to $INSTALL_DIR"
mkdir -p "$INSTALL_DIR/daemon" "$INSTALL_DIR/hooks" "$INSTALL_DIR/bin" "$BIN_DIR"

# Copy files (flat layout)
cp "$SCRIPT_DIR/lmuxd.py"        "$INSTALL_DIR/daemon/lmuxd.py"
cp "$SCRIPT_DIR/claude_hooks.py" "$INSTALL_DIR/hooks/claude_hooks.py"
cp "$SCRIPT_DIR/lmux"            "$INSTALL_DIR/bin/lmux"

chmod +x "$INSTALL_DIR/bin/lmux"

# Symlink CLI into PATH
ln -sf "$INSTALL_DIR/bin/lmux"        "$BIN_DIR/lmux"
ln -sf "$INSTALL_DIR/daemon/lmuxd.py" "$BIN_DIR/lmuxd"
chmod +x "$BIN_DIR/lmuxd"

echo "==> Installed: lmux + lmuxd"

# ── Fish shell integration ──────────────────────────────────────────────────────
FISH_CONF="$HOME/.config/fish/conf.d/lmux.fish"
cat > "$FISH_CONF" << 'FISH'
# lmux — auto-start daemon and set workspace per directory
fish_add_path $HOME/.local/bin

# Auto-detect workspace name from git root when directory changes
function __lmux_set_workspace --on-variable PWD
    set -l git_root (git rev-parse --show-toplevel 2>/dev/null)
    if test -n "$git_root"
        set -gx LMUX_WORKSPACE (basename $git_root)
    else
        set -gx LMUX_WORKSPACE default
    end
end

# Start daemon if not running (silent)
if not test -S /tmp/lmux.sock
    nohup python3 ~/.config/lmux/daemon/lmuxd.py > /tmp/lmuxd.log 2>&1 &
    disown
end
FISH

echo "==> Fish config written to $FISH_CONF"

# ── systemd user service (auto-start on login) ─────────────────────────────────
SYSTEMD_DIR="$HOME/.config/systemd/user"
mkdir -p "$SYSTEMD_DIR"
cat > "$SYSTEMD_DIR/lmuxd.service" << SERVICE
[Unit]
Description=lmux notification daemon
After=default.target

[Service]
ExecStart=/usr/bin/python3 $INSTALL_DIR/daemon/lmuxd.py
Restart=on-failure
RestartSec=2

[Install]
WantedBy=default.target
SERVICE

echo "==> systemd service written"
echo "    To enable auto-start on login: systemctl --user enable --now lmuxd"

# ── Claude Code hooks snippet ───────────────────────────────────────────────────
echo ""
echo "==> To wire Claude Code hooks, add this to your project's .claude/settings.json:"
cat << 'JSON'
{
  "hooks": {
    "Stop": [
      {
        "type": "command",
        "command": "python3 ~/.config/lmux/hooks/claude_hooks.py stop"
      }
    ],
    "PostToolUse": [
      {
        "type": "command",
        "command": "python3 ~/.config/lmux/hooks/claude_hooks.py post_tool_use"
      }
    ],
    "Notification": [
      {
        "type": "command",
        "command": "python3 ~/.config/lmux/hooks/claude_hooks.py notification"
      }
    ]
  }
}
JSON

echo ""
echo "✓ Done. Open a new terminal, then try:"
echo "    lmux status"
echo "    lmux notify 'hello' --workspace myproject"
