---
id: rule_database
domain: database
priority: 90
keywords: [veritabanı, database, db, sql, sqlite, postgresql, tablo, şema, model, index, fts5, wal, migration]
---
- Veritabanı katmanı SQLAlchemy ORM ile modellenir.
- SQLite eşzamanlılığında WAL modu, `busy_timeout`, foreign key kısıtları ve tekil yazma kilidi şarttır.
- Arama gereksinimlerinde FTS5 veya uygun indeksleme stratejisini açıkça belirt.
