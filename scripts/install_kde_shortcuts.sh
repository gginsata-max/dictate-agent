#!/usr/bin/env bash
set -euo pipefail

cat <<'EOF'
=== KDE Plasma Kısayol Kurulum Rehberi ===
Sistem Ayarları -> Kısayollar -> Özel Komut Ekle adımlarından şu kısayolları tanımlayabilirsiniz:

1. Dikteyi Başlat / Durdur + Pop-Up Göster (Önerilen: Meta+D veya Alt+Space):
   python3 /home/me/kod/hobi_proje/dictate_agent/dictate_ctl.py toggle

2. Pop-Up Aç / Gizle:
   python3 /home/me/kod/hobi_proje/dictate_agent/dictate_ctl.py popup

3. Aktif Oturumda Dikteye Devam Et:
   python3 /home/me/kod/hobi_proje/dictate_agent/dictate_ctl.py continue

4. Son Nihai Çıktıyı Panoya Kopyala:
   python3 /home/me/kod/hobi_proje/dictate_agent/dictate_ctl.py copy

İsteğe bağlı systemd user servisi kurulumu:
  mkdir -p ~/.config/systemd/user
  cp /home/me/kod/hobi_proje/dictate_agent/scripts/dictate-agent.service ~/.config/systemd/user/
  systemctl --user daemon-reload && systemctl --user enable --now dictate-agent.service
EOF
