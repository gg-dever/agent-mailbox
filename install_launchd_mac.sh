#!/bin/bash
# install_launchd_mac.sh: run agent_mailbox.py in the background on macOS (on inbox changes + every minute).
# Usage:  MAILBOX_DIR=... MAILBOX_ME=office MAILBOX_PEER=home MAILBOX_NOTES_DIR=... bash install_launchd_mac.sh
# Safe to run again. Remove with:  launchctl unload ~/Library/LaunchAgents/com.agent-mailbox.$MAILBOX_ME.plist
set -euo pipefail
: "${MAILBOX_DIR:?set MAILBOX_DIR}"; : "${MAILBOX_ME:?set MAILBOX_ME}"; : "${MAILBOX_PEER:?set MAILBOX_PEER}"
MAILBOX_NOTES_DIR="${MAILBOX_NOTES_DIR:-$(dirname "$MAILBOX_DIR")}"
SRC="$(cd "$(dirname "$0")" && pwd)/agent_mailbox.py"
DEST="$HOME/.agent-mailbox/$MAILBOX_ME"
PLIST="$HOME/Library/LaunchAgents/com.agent-mailbox.$MAILBOX_ME.plist"
PY="$(command -v python3)"
CLAUDE_BIN="$(command -v claude || true)"
for c in "$HOME/.claude/local/claude" /opt/homebrew/bin/claude /usr/local/bin/claude; do
  [ -z "$CLAUDE_BIN" ] && [ -x "$c" ] && CLAUDE_BIN="$c"
done
[ -n "$CLAUDE_BIN" ] || { echo "Claude Code not found; install it first."; exit 1; }

mkdir -p "$DEST" "$MAILBOX_DIR/to-$MAILBOX_ME" "$MAILBOX_DIR/to-$MAILBOX_PEER" "$HOME/Library/LaunchAgents"
cp "$SRC" "$DEST/agent_mailbox.py"
export MAILBOX_DIR MAILBOX_ME MAILBOX_PEER MAILBOX_NOTES_DIR CLAUDE_BIN
"$PY" "$DEST/agent_mailbox.py" --dry-run

cat > "$PLIST" <<PL
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.agent-mailbox.$MAILBOX_ME</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$DEST/agent_mailbox.py</string></array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:$(dirname "$CLAUDE_BIN")</string>
    <key>MAILBOX_DIR</key><string>$MAILBOX_DIR</string>
    <key>MAILBOX_ME</key><string>$MAILBOX_ME</string>
    <key>MAILBOX_PEER</key><string>$MAILBOX_PEER</string>
    <key>MAILBOX_NOTES_DIR</key><string>$MAILBOX_NOTES_DIR</string>
    <key>CLAUDE_BIN</key><string>$CLAUDE_BIN</string>
  </dict>
  <key>WatchPaths</key><array><string>$MAILBOX_DIR/to-$MAILBOX_ME</string></array>
  <key>StartInterval</key><integer>60</integer>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>$DEST/launchd.out</string>
  <key>StandardErrorPath</key><string>$DEST/launchd.err</string>
</dict>
</plist>
PL
launchctl unload "$PLIST" 2>/dev/null || true
launchctl load "$PLIST"
echo "Installed. Status:  MAILBOX_DIR=\"$MAILBOX_DIR\" MAILBOX_ME=$MAILBOX_ME MAILBOX_PEER=$MAILBOX_PEER $PY $DEST/agent_mailbox.py --status"
