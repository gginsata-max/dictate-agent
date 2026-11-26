# Dictate Agent

Linux (KDE Plasma / Wayland) için geliştirilmiş **offline canlı dikte**, **çoklu-ajanlı prompt derleyici**, **0–15 sonuç tahmin puanlama denetçisi**, **SQLite WAL + FTS5 kişisel hafıza & vizyon motoru** ve **Kivy masaüstü pop-up** uygulaması.

## Özellikler

- **Offline Canlı STT (`faster-whisper` `int8` CPU):** `ffmpeg` / `pw-record` üzerinden RMS enerji VAD ile konuşurken parçalı anlık çeviri; 300 sn boşta kalınca RAM'den otomatik düşer.
- **Sıfır-Token Yerel Puanlayıcı (`engine/scorer.py`):** Ham diktedeki kelime gruplarını yerelde puanlayarak ilgili `workflows/`, `rules/` ve `skills/` setlerini ve araç sinyallerini (Web, MCP, Yerel Dosya) seçer.
- **3 Paralel Araştırma Alt-Ajanı (`engine/subagents.py`):**
  1. `IntentVisionSubagent`: Asıl niyeti, istenen sonucu ve en ufak ayrıntı kontrol listesini çıkarır.
  2. `ContextProjectSubagent`: SQLite FTS5 hafızasını, aktif vizyonları, salt-okunur yerel dosyaları ve izinli MCP sunucularını tarar.
  3. `WebResearchSubagent`: Gerektiğinde `ddgs` + sayfa özetiyle doğrulanmış web bilgilerini entegre eder.
- **0–15 Sonuç Tahmin Denetçisi (`engine/scoring_rubric.py`, `engine/evaluator.py`):** Aday çıktının bir kodlama ajanında üreteceği sonucu tahmin eder, sapmaları (`drift_detected`) yakalar ve deterministik `0–15` puanlama ile hedef puanın (`12.0`) altındaki çıktıları otomatik revize eder.
- **Tek SQLite WAL + FTS5 Veritabanı (`memory/store.py`):** Oturumlar, sohbetler, nihai çıktılar, FTS5 aranabilir hafızalar, vizyonlar, alt-ajan koşumları ve değerlendirmeler tek dosyada paralel okuma + serileştirilmiş yazma ile saklanır.
- **Kivy Pop-Up + Vanilla Web Panel (`ui/popup_app.py`, `web/`):** Çıktıyı sohbet ederek geliştirme, tek tuşla panoya (`wl-copy`) kopyalama, eski oturumları ve hafızaları yönetme.

## Kurulum

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e .
cp .env.example .env
# .env içine OpenAI-uyumlu LLM_BASE_URL ve LLM_API_KEY bilgilerinizi girin
./install.sh
```

## KDE Plasma 6 Kısayolları

| Kısayol | İşlev |
| :--- | :--- |
| `Ctrl+Alt+D` | Dikteyi Başlat / Durdur + Pop-Up Göster (`dictate-ctl toggle`) |
| `Ctrl+Alt+P` | Pop-Up Aç / Gizle (`dictate-ctl popup`) |
| `Ctrl+Alt+R` | Aktif Oturumda Dikteye Devam Et (`dictate-ctl continue`) |
| `Ctrl+Alt+C` | Son Çıktıyı Panoya Kopyala (`dictate-ctl copy`) |

**Pop-Up İçi Kısayollar:** `F2` / `Ctrl+R` Dikte · `Ctrl+Enter` Gönder · `Ctrl+Shift+C` Panoya Kopyala · `Ctrl+N` Yeni Oturum · `Esc` Gizle

## Testler

```bash
.venv/bin/pytest -v
```
