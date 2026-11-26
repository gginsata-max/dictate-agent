#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="$HOME/.local/bin"
APP_DIR="$HOME/.local/share/applications"
SYSTEMD_DIR="$HOME/.config/systemd/user"

mkdir -p "$BIN_DIR" "$APP_DIR" "$SYSTEMD_DIR"

# 1. Global CLI wrappers in ~/.local/bin
cat > "$BIN_DIR/dictate-ctl" <<EOF
#!/usr/bin/env bash
exec /usr/bin/python3 "$PROJECT_DIR/dictate_ctl.py" "\$@"
EOF
chmod +x "$BIN_DIR/dictate-ctl"

cat > "$BIN_DIR/dictate-agent" <<EOF
#!/usr/bin/env bash
exec "$PROJECT_DIR/scripts/start_all.sh" "\$@"
EOF
chmod +x "$BIN_DIR/dictate-agent"

# 2. systemd --user daemon service
cat > "$SYSTEMD_DIR/dictate-agent.service" <<EOF
[Unit]
Description=Dictate Agent FastAPI Daemon
After=network.target pipewire.service

[Service]
Type=simple
WorkingDirectory=$PROJECT_DIR
ExecStart=$PROJECT_DIR/scripts/start_server.sh
Restart=on-failure
RestartSec=3

[Install]
WantedBy=default.target
EOF
systemctl --user daemon-reload
systemctl --user enable --now dictate-agent.service

# 3. Desktop entries (App Menu + KDE Plasma 6 global shortcut services)
cat > "$APP_DIR/dictate-agent.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dictate Agent
Comment=Offline AI Dictation & Multi-Agent Prompt Compiler
Exec=$BIN_DIR/dictate-agent
Icon=audio-input-microphone
Terminal=false
Categories=Utility;Development;
EOF

cat > "$APP_DIR/dictate-agent-toggle.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dictate Agent: Dikte Başlat/Durdur
Exec=$BIN_DIR/dictate-ctl toggle
Icon=audio-input-microphone
NoDisplay=true
EOF

cat > "$APP_DIR/dictate-agent-popup.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dictate Agent: Pop-Up Aç/Gizle
Exec=$BIN_DIR/dictate-ctl popup
Icon=window-new
NoDisplay=true
EOF

cat > "$APP_DIR/dictate-agent-continue.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dictate Agent: Dikteye Devam Et
Exec=$BIN_DIR/dictate-ctl continue
Icon=media-record
NoDisplay=true
EOF

cat > "$APP_DIR/dictate-agent-copy.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Dictate Agent: Son Çıktıyı Kopyala
Exec=$BIN_DIR/dictate-ctl copy
Icon=edit-copy
NoDisplay=true
EOF

# 4. KDE Plasma 6 global shortcuts (conflict-free)
if command -v kwriteconfig6 >/dev/null 2>&1; then
  kwriteconfig6 --file kglobalshortcutsrc --group "services" --group "dictate-agent-toggle.desktop" --key "_launch" "Ctrl+Alt+D"
  kwriteconfig6 --file kglobalshortcutsrc --group "services" --group "dictate-agent-popup.desktop" --key "_launch" "Ctrl+Alt+P"
  kwriteconfig6 --file kglobalshortcutsrc --group "services" --group "dictate-agent-continue.desktop" --key "_launch" "Ctrl+Alt+R"
  kwriteconfig6 --file kglobalshortcutsrc --group "services" --group "dictate-agent-copy.desktop" --key "_launch" "Ctrl+Alt+C"
fi

if command -v kbuildsycoca6 >/dev/null 2>&1; then
  kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
fi

if systemctl --user is-active --quiet plasma-kglobalaccel.service 2>/dev/null; then
  systemctl --user restart plasma-kglobalaccel.service || true
fi

echo "Kurulum tamamlandı!"
