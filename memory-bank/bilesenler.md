# Bileşenler
- `memory/` — SQLAlchemy ORM + SQLite WAL + FTS5 (`models.py`, `store.py`)
- `knowledge/` — Master system prompt, kurallar, iş akışları, yetenekler
- `tools/` — Salt-okunur yerel dosya, MCP istemci, web arama, Wayland pano (`wl-copy`)
- `engine/` — Yerel puanlayıcı, 0–15 rubrik, LLM istemci, 3 paralel alt-ajan, değerlendirici, orkestratör
- `daemon/` — Canlı ses akışı (`pw-record`/`ffmpeg`), `faster-whisper` STT, FastAPI + WebSocket sunucu
- `ui/` — Kivy masaüstü pop-up (`popup_app.py`)
- `web/` — Vanilla HTML/CSS/JS yardımcı panel
- `dictate_ctl.py` — KDE kısayol CLI kontrolcüsü
