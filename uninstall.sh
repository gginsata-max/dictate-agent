#!/usr/bin/env bash
set -euo pipefail

systemctl --user disable --now dictate-agent.service 2>/dev/null || true
rm -f "$HOME/.config/systemd/user/dictate-agent.service"
systemctl --user daemon-reload

rm -f "$HOME/.local/bin/dictate-ctl" "$HOME/.local/bin/dictate-agent"
rm -f "$HOME/.local/share/applications/dictate-agent.desktop" \
      "$HOME/.local/share/applications/dictate-agent-toggle.desktop" \
      "$HOME/.local/share/applications/dictate-agent-popup.desktop" \
      "$HOME/.local/share/applications/dictate-agent-continue.desktop" \
      "$HOME/.local/share/applications/dictate-agent-copy.desktop"

if command -v kwriteconfig6 >/dev/null 2>&1; then
  for grp in dictate-agent-toggle.desktop dictate-agent-popup.desktop dictate-agent-continue.desktop dictate-agent-copy.desktop; do
    kwriteconfig6 --file kglobalshortcutsrc --group "services" --group "$grp" --key "_launch" --delete || true
  done
fi

if systemctl --user is-active --quiet plasma-kglobalaccel.service 2>/dev/null; then
  systemctl --user restart plasma-kglobalaccel.service || true
fi

echo "Dictate Agent sistem kurulumu kaldırıldı."
