# Karar Günlüğü
1. **Python 3.12 + Sistem Kivy Hibrit Başlatıcı:** `faster-whisper` için `uv` ile Python 3.12 `.venv` kullanılır; Kivy pop-up başlatıcısı (`scripts/run_popup.sh`) Kivy'nin kurulu olduğu Python yorumlayıcısını otomatik seçer.
2. **Tek SQLite WAL + FTS5 Dosyası:** `data/dictate_memory.sqlite` tüm oturum, mesaj, nihai çıktı, memory, vizyon, alt-ajan koşumu ve 0–15 değerlendirme verilerini paralel okuma ve serileştirilmiş yazma ile saklar.
3. **0–15 Deterministik Puanlama Rubriği:** LLM'in aritmetik hatası yapmasını önlemek için 5 alt kriter (4+3+3+3+2=15) Python tarafında toplanıp sınıflandırılır.
