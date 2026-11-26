"""Thread-safe, WAL-enabled SQLite MemoryStore with FTS5 search."""

from __future__ import annotations

import asyncio
import json
import re
import threading
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, desc, event, select, text
from sqlalchemy.orm import sessionmaker

from memory.models import (
    AgentRun,
    Base,
    Evaluation,
    FinalOutput,
    MemoryItem,
    Message,
    Session,
    Vision,
    utcnow,
)

DEFAULT_VISION = {
    "scope": "global",
    "title": "Genel Mühendislik ve Agentic Sistemler Vizyonu",
    "statement": (
        "Dağınık sesli veya yazılı fikirleri, kullanıcının geçmiş tercihleri, proje bağlamı ve "
        "doğrulanmış verilerle birleştirerek kodlama ajanlarının (Antigravity, ChatGPT, OpenCode) "
        "tek seferde yüksek doğrulukla uygulayabileceği net, eksiksiz ve sadık talimatlara dönüştürmek."
    ),
    "principles": [
        "İlk metnin asıl niyetini ve en ufak ayrıntıyı asla kaybetme veya başka yöne saptırma.",
        "Uçtan uca çalışan, test edilmiş ve gerçek veriye dayalı sistemler kur.",
        "Python arka uç (FastAPI/SQLAlchemy), Vanilla HTML/CSS/JS ön yüz ve Kivy masaüstü çizgisini koru.",
        "Token ve sistem kaynaklarını verimli kullan.",
    ],
    "goals": [
        "Yüksek olasılıkla istenilen sonucu üreten (12-15/15) prompt çıktıları derlemek.",
        "Geçmiş oturumlardan ve proje yapısından öğrenen kişisel hafıza oluşturmak.",
    ],
    "anti_goals": [
        "Kullanıcının istemediği yönde kapsam genişletmek veya halüsinasyon eklemek.",
        "Yalnızca yüzeysel özet çıkarıp teknik ayrıntıları yutmak.",
    ],
}


def _sanitize_fts_query(raw_query: str) -> str:
    tokens = re.findall(r"[0-9A-Za-zçğıöşüÇĞİÖŞÜ_]+", raw_query.lower())
    unique = []
    for tok in tokens:
        if len(tok) >= 2 and tok not in unique:
            unique.append(tok)
    if not unique:
        return ""
    return " OR ".join(f'"{t}"*' for t in unique[:10])


class MemoryStore:
    """Concurrent-read, serialized-write SQLite WAL + FTS5 persistence layer."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._write_lock = threading.RLock()

        self.engine = create_engine(
            f"sqlite:///{self.db_path}",
            connect_args={"check_same_thread": False, "timeout": 10},
            pool_pre_ping=True,
        )

        @event.listens_for(self.engine, "connect")
        def _set_sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
            cursor = dbapi_conn.cursor()
            cursor.execute("PRAGMA journal_mode=WAL;")
            cursor.execute("PRAGMA synchronous=NORMAL;")
            cursor.execute("PRAGMA busy_timeout=10000;")
            cursor.execute("PRAGMA foreign_keys=ON;")
            cursor.execute("PRAGMA temp_store=MEMORY;")
            cursor.close()

        self.SessionLocal = sessionmaker(bind=self.engine, expire_on_commit=False)
        self.init_db()

    def init_db(self) -> None:
        with self._write_lock:
            Base.metadata.create_all(self.engine)
            with self.engine.begin() as conn:
                conn.execute(
                    text(
                        """
                        CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                            memory_id UNINDEXED,
                            title,
                            content,
                            keywords,
                            domain
                        );
                        """
                    )
                )
            with self.SessionLocal() as db:
                has_vision = db.execute(select(Vision.id).limit(1)).first()
                if not has_vision:
                    v = Vision(
                        scope=DEFAULT_VISION["scope"],
                        title=DEFAULT_VISION["title"],
                        statement=DEFAULT_VISION["statement"],
                        principles_json=json.dumps(DEFAULT_VISION["principles"], ensure_ascii=False),
                        goals_json=json.dumps(DEFAULT_VISION["goals"], ensure_ascii=False),
                        anti_goals_json=json.dumps(DEFAULT_VISION["anti_goals"], ensure_ascii=False),
                        active=True,
                    )
                    db.add(v)
                    db.commit()

    def close(self) -> None:
        self.engine.dispose()

    # -------------------- Sessions --------------------
    def create_session(
        self,
        title: str = "Yeni Dikte Oturumu",
        active_project_path: str | None = None,
        mode: str = "deep",
    ) -> dict[str, Any]:
        with self._write_lock, self.SessionLocal() as db:
            sess = Session(
                title=title[:255],
                active_project_path=active_project_path,
                mode=mode,
            )
            db.add(sess)
            db.commit()
            db.refresh(sess)
            return self._session_dict(sess)

    def update_session(self, session_id: int, **kwargs: Any) -> dict[str, Any] | None:
        with self._write_lock, self.SessionLocal() as db:
            sess = db.get(Session, session_id)
            if not sess:
                return None
            for k, v in kwargs.items():
                if hasattr(sess, k) and v is not None:
                    setattr(sess, k, v)
            sess.updated_at = utcnow()
            db.commit()
            db.refresh(sess)
            return self._session_dict(sess)

    def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.SessionLocal() as db:
            rows = db.execute(select(Session).order_by(desc(Session.updated_at)).limit(limit)).scalars().all()
            out = []
            for s in rows:
                latest = db.execute(
                    select(FinalOutput)
                    .where(FinalOutput.session_id == s.id, FinalOutput.is_latest.is_(True))
                    .order_by(desc(FinalOutput.id))
                    .limit(1)
                ).scalar_one_or_none()
                d = self._session_dict(s)
                d["latest_score"] = latest.score_total if latest else None
                d["latest_tier"] = latest.score_tier if latest else None
                d["latest_preview"] = (latest.content[:140] + "...") if latest and len(latest.content) > 140 else (latest.content if latest else "")
                out.append(d)
            return out

    def get_session_detail(self, session_id: int) -> dict[str, Any] | None:
        with self.SessionLocal() as db:
            sess = db.get(Session, session_id)
            if not sess:
                return None
            msgs = db.execute(select(Message).where(Message.session_id == session_id).order_by(Message.id)).scalars().all()
            outputs = db.execute(select(FinalOutput).where(FinalOutput.session_id == session_id).order_by(desc(FinalOutput.version))).scalars().all()
            runs = db.execute(select(AgentRun).where(AgentRun.session_id == session_id).order_by(desc(AgentRun.id)).limit(30)).scalars().all()
            evals = db.execute(select(Evaluation).where(Evaluation.session_id == session_id).order_by(desc(Evaluation.id)).limit(20)).scalars().all()
            return {
                "session": self._session_dict(sess),
                "messages": [self._message_dict(m) for m in msgs],
                "final_outputs": [self._output_dict(o) for o in outputs],
                "agent_runs": [self._run_dict(r) for r in runs],
                "evaluations": [self._eval_dict(e) for e in evals],
            }

    def delete_session(self, session_id: int) -> bool:
        with self._write_lock, self.SessionLocal() as db:
            sess = db.get(Session, session_id)
            if not sess:
                return False
            db.delete(sess)
            db.commit()
            return True

    # -------------------- Messages & Outputs --------------------
    def add_message(self, session_id: int, role: str, content: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._write_lock, self.SessionLocal() as db:
            msg = Message(
                session_id=session_id,
                role=role,
                content=content,
                metadata_json=json.dumps(metadata or {}, ensure_ascii=False),
            )
            db.add(msg)
            sess = db.get(Session, session_id)
            if sess:
                sess.updated_at = utcnow()
            db.commit()
            db.refresh(msg)
            return self._message_dict(msg)

    def get_recent_messages(self, session_id: int, limit: int = 12) -> list[dict[str, Any]]:
        with self.SessionLocal() as db:
            rows = db.execute(
                select(Message).where(Message.session_id == session_id).order_by(desc(Message.id)).limit(limit)
            ).scalars().all()
            return [self._message_dict(m) for m in reversed(rows)]

    def add_final_output(
        self,
        session_id: int,
        content: str,
        score_total: float = 0.0,
        score_tier: str = "unscored",
        copied_to_clipboard: bool = False,
    ) -> dict[str, Any]:
        with self._write_lock, self.SessionLocal() as db:
            prev_latest = db.execute(
                select(FinalOutput).where(FinalOutput.session_id == session_id, FinalOutput.is_latest.is_(True))
            ).scalars().all()
            max_ver = 0
            for item in prev_latest:
                item.is_latest = False
                max_ver = max(max_ver, item.version)
            all_max = db.execute(
                select(FinalOutput.version).where(FinalOutput.session_id == session_id).order_by(desc(FinalOutput.version)).limit(1)
            ).scalar_one_or_none()
            next_ver = (all_max or max_ver) + 1
            out = FinalOutput(
                session_id=session_id,
                version=next_ver,
                content=content,
                score_total=score_total,
                score_tier=score_tier,
                is_latest=True,
                copied_to_clipboard=copied_to_clipboard,
            )
            db.add(out)
            sess = db.get(Session, session_id)
            if sess:
                sess.updated_at = utcnow()
            db.commit()
            db.refresh(out)
            return self._output_dict(out)

    def get_latest_output(self, session_id: int | None = None) -> dict[str, Any] | None:
        with self.SessionLocal() as db:
            stmt = select(FinalOutput).where(FinalOutput.is_latest.is_(True))
            if session_id is not None:
                stmt = stmt.where(FinalOutput.session_id == session_id)
            row = db.execute(stmt.order_by(desc(FinalOutput.id)).limit(1)).scalar_one_or_none()
            return self._output_dict(row) if row else None

    # -------------------- Agent Runs & Evaluations --------------------
    def add_agent_run(
        self,
        session_id: int,
        turn_id: str,
        agent_name: str,
        status: str,
        input_summary: str,
        output_data: dict[str, Any],
        tools_used: list[str] | None = None,
        duration_ms: int = 0,
        token_usage: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._write_lock, self.SessionLocal() as db:
            run = AgentRun(
                session_id=session_id,
                turn_id=turn_id,
                agent_name=agent_name,
                status=status,
                input_summary=input_summary[:1000],
                output_json=json.dumps(output_data, ensure_ascii=False),
                tools_used_json=json.dumps(tools_used or [], ensure_ascii=False),
                duration_ms=duration_ms,
                token_usage_json=json.dumps(token_usage or {}, ensure_ascii=False),
            )
            db.add(run)
            db.commit()
            db.refresh(run)
            return self._run_dict(run)

    def add_evaluation(
        self,
        session_id: int,
        iteration: int,
        raw_intent_summary: str,
        desired_outcome: str,
        predicted_outcome: str,
        drift_detected: bool,
        drift_notes: str,
        sub_scores: dict[str, float],
        total_score: float,
        tier_code: str,
        tier_label: str,
        missing_details: list[str],
        improvement_instructions: str,
        output_id: int | None = None,
    ) -> dict[str, Any]:
        with self._write_lock, self.SessionLocal() as db:
            ev = Evaluation(
                session_id=session_id,
                output_id=output_id,
                iteration=iteration,
                raw_intent_summary=raw_intent_summary,
                desired_outcome=desired_outcome,
                predicted_outcome=predicted_outcome,
                drift_detected=drift_detected,
                drift_notes=drift_notes,
                sub_scores_json=json.dumps(sub_scores, ensure_ascii=False),
                total_score=total_score,
                tier_code=tier_code,
                tier_label=tier_label,
                missing_details_json=json.dumps(missing_details, ensure_ascii=False),
                improvement_instructions=improvement_instructions,
            )
            db.add(ev)
            db.commit()
            db.refresh(ev)
            return self._eval_dict(ev)

    # -------------------- Memories (SQLite + FTS5) --------------------
    def add_memory(
        self,
        title: str,
        content: str,
        category: str = "summary",
        domain: str = "general",
        keywords: str = "",
        confidence: float = 0.8,
        session_id: int | None = None,
    ) -> dict[str, Any]:
        with self._write_lock, self.SessionLocal() as db:
            mem = MemoryItem(
                session_id=session_id,
                category=category,
                domain=domain,
                title=title[:255],
                content=content,
                keywords=keywords[:512],
                confidence=confidence,
            )
            db.add(mem)
            db.commit()
            db.refresh(mem)
            db.execute(
                text(
                    "INSERT INTO memories_fts(memory_id, title, content, keywords, domain) "
                    "VALUES (:mid, :title, :content, :keywords, :domain)"
                ),
                {
                    "mid": mem.id,
                    "title": mem.title,
                    "content": mem.content,
                    "keywords": mem.keywords,
                    "domain": mem.domain,
                },
            )
            db.commit()
            return self._memory_dict(mem)

    def list_memories(self, domain: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        with self.SessionLocal() as db:
            stmt = select(MemoryItem)
            if domain:
                stmt = stmt.where(MemoryItem.domain == domain)
            rows = db.execute(stmt.order_by(desc(MemoryItem.updated_at)).limit(limit)).scalars().all()
            return [self._memory_dict(m) for m in rows]

    def search_memories(self, query: str, limit: int = 8) -> list[dict[str, Any]]:
        fts_query = _sanitize_fts_query(query)
        if not fts_query:
            return self.list_memories(limit=limit)
        with self.SessionLocal() as db:
            rows = db.execute(
                text(
                    """
                    SELECT m.id, m.session_id, m.category, m.domain, m.title, m.content,
                           m.keywords, m.confidence, m.created_at, m.updated_at
                    FROM memories_fts f
                    JOIN memories m ON m.id = f.memory_id
                    WHERE memories_fts MATCH :q
                    ORDER BY bm25(memories_fts)
                    LIMIT :lim
                    """
                ),
                {"q": fts_query, "lim": limit},
            ).mappings().all()
            if not rows:
                return self.list_memories(limit=min(limit, 5))
            return [
                {
                    "id": r["id"],
                    "session_id": r["session_id"],
                    "category": r["category"],
                    "domain": r["domain"],
                    "title": r["title"],
                    "content": r["content"],
                    "keywords": r["keywords"],
                    "confidence": r["confidence"],
                    "created_at": str(r["created_at"]),
                    "updated_at": str(r["updated_at"]),
                }
                for r in rows
            ]

    def delete_memory(self, memory_id: int) -> bool:
        with self._write_lock, self.SessionLocal() as db:
            mem = db.get(MemoryItem, memory_id)
            if not mem:
                return False
            db.execute(text("DELETE FROM memories_fts WHERE memory_id = :mid"), {"mid": memory_id})
            db.delete(mem)
            db.commit()
            return True

    # -------------------- Visions --------------------
    def list_visions(self, active_only: bool = False) -> list[dict[str, Any]]:
        with self.SessionLocal() as db:
            stmt = select(Vision)
            if active_only:
                stmt = stmt.where(Vision.active.is_(True))
            rows = db.execute(stmt.order_by(desc(Vision.updated_at))).scalars().all()
            return [self._vision_dict(v) for v in rows]

    def add_vision(
        self,
        title: str,
        statement: str,
        scope: str = "global",
        principles: list[str] | None = None,
        goals: list[str] | None = None,
        anti_goals: list[str] | None = None,
        active: bool = True,
    ) -> dict[str, Any]:
        with self._write_lock, self.SessionLocal() as db:
            v = Vision(
                scope=scope,
                title=title[:255],
                statement=statement,
                principles_json=json.dumps(principles or [], ensure_ascii=False),
                goals_json=json.dumps(goals or [], ensure_ascii=False),
                anti_goals_json=json.dumps(anti_goals or [], ensure_ascii=False),
                active=active,
            )
            db.add(v)
            db.commit()
            db.refresh(v)
            return self._vision_dict(v)

    def update_vision(self, vision_id: int, **kwargs: Any) -> dict[str, Any] | None:
        with self._write_lock, self.SessionLocal() as db:
            v = db.get(Vision, vision_id)
            if not v:
                return None
            for k in ("scope", "title", "statement", "active"):
                if k in kwargs and kwargs[k] is not None:
                    setattr(v, k, kwargs[k])
            for list_key, col_name in (
                ("principles", "principles_json"),
                ("goals", "goals_json"),
                ("anti_goals", "anti_goals_json"),
            ):
                if list_key in kwargs and kwargs[list_key] is not None:
                    setattr(v, col_name, json.dumps(kwargs[list_key], ensure_ascii=False))
            v.updated_at = utcnow()
            db.commit()
            db.refresh(v)
            return self._vision_dict(v)

    # -------------------- Async Wrappers --------------------
    async def a_get_active_context(self, query: str, session_id: int, project_path: str | None = None) -> dict[str, Any]:
        def _fetch() -> dict[str, Any]:
            memories = self.search_memories(query, limit=6)
            visions = self.list_visions(active_only=True)
            if project_path:
                visions = [v for v in visions if v["scope"] in ("global", project_path)]
            recent_msgs = self.get_recent_messages(session_id, limit=8)
            latest_out = self.get_latest_output(session_id)
            return {
                "memories": memories,
                "visions": visions,
                "recent_messages": recent_msgs,
                "latest_output": latest_out,
            }

        return await asyncio.to_thread(_fetch)

    # -------------------- Serializers --------------------
    @staticmethod
    def _session_dict(s: Session) -> dict[str, Any]:
        return {
            "id": s.id,
            "title": s.title,
            "active_project_path": s.active_project_path,
            "mode": s.mode,
            "detected_domain": s.detected_domain,
            "status": s.status,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        }

    @staticmethod
    def _message_dict(m: Message) -> dict[str, Any]:
        return {
            "id": m.id,
            "session_id": m.session_id,
            "role": m.role,
            "content": m.content,
            "metadata": json.loads(m.metadata_json or "{}"),
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }

    @staticmethod
    def _output_dict(o: FinalOutput) -> dict[str, Any]:
        return {
            "id": o.id,
            "session_id": o.session_id,
            "version": o.version,
            "content": o.content,
            "score_total": o.score_total,
            "score_tier": o.score_tier,
            "is_latest": o.is_latest,
            "copied_to_clipboard": o.copied_to_clipboard,
            "created_at": o.created_at.isoformat() if o.created_at else None,
        }

    @staticmethod
    def _memory_dict(m: MemoryItem) -> dict[str, Any]:
        return {
            "id": m.id,
            "session_id": m.session_id,
            "category": m.category,
            "domain": m.domain,
            "title": m.title,
            "content": m.content,
            "keywords": m.keywords,
            "confidence": m.confidence,
            "created_at": m.created_at.isoformat() if m.created_at else None,
            "updated_at": m.updated_at.isoformat() if m.updated_at else None,
        }

    @staticmethod
    def _vision_dict(v: Vision) -> dict[str, Any]:
        return {
            "id": v.id,
            "scope": v.scope,
            "title": v.title,
            "statement": v.statement,
            "principles": json.loads(v.principles_json or "[]"),
            "goals": json.loads(v.goals_json or "[]"),
            "anti_goals": json.loads(v.anti_goals_json or "[]"),
            "active": v.active,
            "updated_at": v.updated_at.isoformat() if v.updated_at else None,
        }

    @staticmethod
    def _run_dict(r: AgentRun) -> dict[str, Any]:
        return {
            "id": r.id,
            "session_id": r.session_id,
            "turn_id": r.turn_id,
            "agent_name": r.agent_name,
            "status": r.status,
            "input_summary": r.input_summary,
            "output": json.loads(r.output_json or "{}"),
            "tools_used": json.loads(r.tools_used_json or "[]"),
            "duration_ms": r.duration_ms,
            "token_usage": json.loads(r.token_usage_json or "{}"),
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }

    @staticmethod
    def _eval_dict(e: Evaluation) -> dict[str, Any]:
        return {
            "id": e.id,
            "session_id": e.session_id,
            "output_id": e.output_id,
            "iteration": e.iteration,
            "raw_intent_summary": e.raw_intent_summary,
            "desired_outcome": e.desired_outcome,
            "predicted_outcome": e.predicted_outcome,
            "drift_detected": e.drift_detected,
            "drift_notes": e.drift_notes,
            "sub_scores": json.loads(e.sub_scores_json or "{}"),
            "total_score": e.total_score,
            "tier_code": e.tier_code,
            "tier_label": e.tier_label,
            "missing_details": json.loads(e.missing_details_json or "[]"),
            "improvement_instructions": e.improvement_instructions,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }
