"""SQLite 存储层：消息、结构化记忆、提醒、关系状态、键值状态。"""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import timedelta
from pathlib import Path
from typing import Any, Iterable

from .util_text import dedup_key, norm_key, similarity
from .util_time import as_local_text, iso, now, parse_iso

SCHEMA = """
CREATE TABLE IF NOT EXISTS conversations (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    title       TEXT NOT NULL DEFAULT '新的对话',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    archived    INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS messages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    conversation_id INTEGER NOT NULL,
    role            TEXT NOT NULL,
    content         TEXT NOT NULL,
    source          TEXT NOT NULL DEFAULT 'chat',
    used_memory     TEXT,
    created_at      TEXT NOT NULL,
    FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, id);
CREATE INDEX IF NOT EXISTS idx_messages_time ON messages(created_at);

CREATE TABLE IF NOT EXISTS memories (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    type              TEXT NOT NULL,
    content           TEXT NOT NULL,
    keywords          TEXT NOT NULL DEFAULT '',
    importance        REAL NOT NULL DEFAULT 0.5,
    confidence        REAL NOT NULL DEFAULT 0.9,
    source            TEXT NOT NULL DEFAULT 'chat',
    dedup_key         TEXT NOT NULL UNIQUE,
    norm_key          TEXT NOT NULL DEFAULT '',
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    last_used_at      TEXT,
    use_count         INTEGER NOT NULL DEFAULT 0,
    expires_at        TEXT,
    pinned            INTEGER NOT NULL DEFAULT 0,
    deleted           INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_memories_type ON memories(type, deleted);

-- 新增依据表；不改写旧记忆，也不猜测旧记忆的来源。
CREATE TABLE IF NOT EXISTS memory_evidence (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    memory_id INTEGER NOT NULL,
    message_id INTEGER NOT NULL,
    evidence TEXT NOT NULL,
    observed_at TEXT NOT NULL,
    event_status TEXT NOT NULL DEFAULT '',
    UNIQUE(memory_id, message_id, evidence),
    FOREIGN KEY(memory_id) REFERENCES memories(id) ON DELETE CASCADE,
    FOREIGN KEY(message_id) REFERENCES messages(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_memory_evidence ON memory_evidence(memory_id, id);

CREATE TABLE IF NOT EXISTS reminders (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    title         TEXT NOT NULL,
    detail        TEXT NOT NULL DEFAULT '',
    due_at        TEXT NOT NULL,
    repeat        TEXT NOT NULL DEFAULT 'none',
    notified      INTEGER NOT NULL DEFAULT 0,
    acknowledged  INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS kv (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS proactive_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    reason     TEXT NOT NULL,
    message_id INTEGER,
    content    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_proactive_time ON proactive_log(created_at);
"""

MEMORY_TYPES = ("profile", "preference", "event", "commitment", "emotion", "temporary", "fact")


class Store:
    def __init__(self, db_path: Path, wal: bool = True) -> None:
        self.path = Path(db_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._write_lock = threading.RLock()
        self._journal_mode = "WAL" if wal else "DELETE"
        # 登记所有工作线程打开的连接，关闭服务时才能全部收掉（Windows 上文件锁很实在）
        self._connections: set[sqlite3.Connection] = set()
        with self._write_lock:
            with self.conn() as conn:
                conn.executescript(SCHEMA)
                self._migrate(conn)
        self.active_conversation_id = self._ensure_conversation()

    # -- 连接 -----------------------------------------------------------
    def conn(self) -> sqlite3.Connection:
        conn = getattr(self._local, "conn", None)
        if conn is None:
            conn = sqlite3.connect(self.path, timeout=15, check_same_thread=False)
            conn.row_factory = sqlite3.Row
            conn.execute(f"PRAGMA journal_mode={self._journal_mode}")
            conn.execute("PRAGMA synchronous=NORMAL")
            conn.execute("PRAGMA foreign_keys=ON")
            conn.execute("PRAGMA busy_timeout=8000")
            self._local.conn = conn
            with self._write_lock:
                self._connections.add(conn)
        return conn

    def close(self) -> None:
        self.close_all()

    def close_all(self) -> None:
        """关闭所有线程（含工作线程）的连接，Windows 上文件才不会被占住。"""
        with self._write_lock:
            pending = list(self._connections)
            self._connections.clear()
        for conn in pending:
            try:
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
            except sqlite3.Error:
                pass
            try:
                conn.close()
            except sqlite3.Error:
                pass
        self._local = threading.local()

    def _migrate(self, conn: sqlite3.Connection) -> None:
        """老库补列：加 norm_key 并回填，避免升级后丢历史记忆。"""
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(memories)")}
        if "norm_key" not in columns:
            conn.execute("ALTER TABLE memories ADD COLUMN norm_key TEXT NOT NULL DEFAULT ''")
            print("[db] 已为 memories 表补充 norm_key 列")
        # 索引必须等列存在之后再建，否则老库升级会直接报 no such column
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_memories_norm ON memories(norm_key, deleted)"
        )
        rows = conn.execute(
            "SELECT id, type, content FROM memories WHERE norm_key='' OR norm_key IS NULL"
        ).fetchall()
        if rows:
            from .util_text import norm_key as compute_norm_key

            for row in rows:
                conn.execute(
                    "UPDATE memories SET norm_key=? WHERE id=?",
                    (compute_norm_key(row["type"], row["content"]), row["id"]),
                )
            print(f"[db] 已回填 {len(rows)} 条记忆的归一化指纹")

        # 改名后，数据库里早期版本写下的默认对话标题还留着老角色名，
        # 它会出现在界面上，所以启动时统一纠正成当前名字。
        # 历史名字集中在 config.LEGACY_PERSONA_NAMES，以后改名往那里追加即可。
        from .config import CONFIG, LEGACY_PERSONA_NAMES

        her_name = CONFIG.get("persona", "name", "")
        if her_name:
            new_title = f"和{her_name}的日常"
            targets = [
                f"和{old}的日常" for old in LEGACY_PERSONA_NAMES
                if old and old != her_name
            ]
            if targets:
                # 占位符数量跟着列表长度走，避免写死个数导致"绑定数不匹配"
                placeholders = " OR ".join("title=?" for _ in targets)
                cur = conn.execute(
                    f"UPDATE conversations SET title=? WHERE {placeholders}",
                    [new_title] + targets,
                )
                if cur.rowcount:
                    print(f"[db] 已把 {cur.rowcount} 个对话标题更新为「{new_title}」")
        conn.commit()

    # -- 对话 -----------------------------------------------------------
    def _ensure_conversation(self) -> int:
        row = self.conn().execute(
            "SELECT id FROM conversations WHERE archived=0 ORDER BY id LIMIT 1"
        ).fetchone()
        if row:
            return int(row["id"])
        stamp = iso()
        from .config import CONFIG

        title = f"和{CONFIG.get('persona', 'name', '可乐')}的日常"
        cur = self.conn().execute(
            "INSERT INTO conversations(title, created_at, updated_at) VALUES(?,?,?)",
            (title, stamp, stamp),
        )
        self.conn().commit()
        return int(cur.lastrowid)

    def conversation_id(self) -> int:
        return self.active_conversation_id

    def new_conversation(self, title: str = "新的对话") -> int:
        stamp = iso()
        with self._write_lock:
            cur = self.conn().execute(
                "INSERT INTO conversations(title, created_at, updated_at) VALUES(?,?,?)",
                (title, stamp, stamp),
            )
            self.conn().commit()
        self.active_conversation_id = int(cur.lastrowid)
        return self.active_conversation_id

    # -- 消息 -----------------------------------------------------------
    def add_message(
        self,
        role: str,
        content: str,
        source: str = "chat",
        used_memory: list[dict] | None = None,
        conversation_id: int | None = None,
        created_at: str | None = None,
    ) -> dict:
        conv = conversation_id or self.conversation_id()
        stamp = created_at or iso()
        payload = json.dumps(used_memory, ensure_ascii=False) if used_memory else None
        with self._write_lock:
            cur = self.conn().execute(
                """INSERT INTO messages(conversation_id, role, content, source, used_memory, created_at)
                   VALUES(?,?,?,?,?,?)""",
                (conv, role, content, source, payload, stamp),
            )
            self.conn().execute(
                "UPDATE conversations SET updated_at=? WHERE id=?", (stamp, conv)
            )
            self.conn().commit()
        return self.get_message(int(cur.lastrowid))  # type: ignore[return-value]

    def get_message(self, message_id: int) -> dict | None:
        row = self.conn().execute("SELECT * FROM messages WHERE id=?", (message_id,)).fetchone()
        return self._message_row(row) if row else None

    def recent_messages(self, limit: int = 40, conversation_id: int | None = None) -> list[dict]:
        conv = conversation_id or self.conversation_id()
        rows = self.conn().execute(
            "SELECT * FROM messages WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
            (conv, limit),
        ).fetchall()
        return [self._message_row(r) for r in reversed(rows)]

    def messages_before(self, message_id: int, limit: int) -> list[dict]:
        rows = self.conn().execute(
            "SELECT * FROM messages WHERE id<? ORDER BY id DESC LIMIT ?",
            (message_id, limit),
        ).fetchall()
        return [self._message_row(r) for r in reversed(rows)]

    def count_messages(self, role: str | None = None) -> int:
        if role:
            row = self.conn().execute(
                "SELECT COUNT(*) AS c FROM messages WHERE role=?", (role,)
            ).fetchone()
        else:
            row = self.conn().execute("SELECT COUNT(*) AS c FROM messages").fetchone()
        return int(row["c"])

    def last_message(self, role: str | None = None) -> dict | None:
        if role:
            row = self.conn().execute(
                "SELECT * FROM messages WHERE role=? ORDER BY id DESC LIMIT 1", (role,)
            ).fetchone()
        else:
            row = self.conn().execute("SELECT * FROM messages ORDER BY id DESC LIMIT 1").fetchone()
        return self._message_row(row) if row else None

    def message_days(self) -> int:
        row = self.conn().execute("SELECT MIN(created_at) AS m FROM messages").fetchone()
        first = parse_iso(row["m"]) if row and row["m"] else None
        if not first:
            return 0
        return max(0, (now().date() - first.astimezone().date()).days)

    def clear_messages(self) -> int:
        with self._write_lock:
            cur = self.conn().execute("DELETE FROM messages")
            self.conn().commit()
        return int(cur.rowcount or 0)

    @staticmethod
    def _message_row(row: sqlite3.Row) -> dict:
        data = dict(row)
        if data.get("used_memory"):
            try:
                data["used_memory"] = json.loads(data["used_memory"])
            except json.JSONDecodeError:
                data["used_memory"] = None
        else:
            data["used_memory"] = None
        return data

    # -- 记忆 -----------------------------------------------------------
    def upsert_memory(
        self,
        mem_type: str,
        content: str,
        importance: float = 0.5,
        confidence: float = 0.9,
        source: str = "chat",
        expires_at: str | None = None,
        pinned: bool = False,
        created_at: str | None = None,
    ) -> dict:
        mem_type = mem_type if mem_type in MEMORY_TYPES else "fact"
        content = (content or "").strip()
        if not content:
            raise ValueError("记忆内容不能为空")
        stamp = created_at or iso()
        key = dedup_key(mem_type, content)
        identity = norm_key(mem_type, content)
        importance = max(0.0, min(1.0, float(importance)))
        confidence = max(0.0, min(1.0, float(confidence)))
        with self._write_lock:
            existing = self.conn().execute(
                "SELECT * FROM memories WHERE dedup_key=? OR (norm_key=? AND deleted=0)",
                (key, identity),
            ).fetchone()
            # 旧版指纹曾把重复数字压掉（11 点 -> 1 点）；不能沿用这个碰撞。
            if existing and norm_key(mem_type, existing["content"]) != identity:
                existing = None
            if existing:
                merged_importance = max(float(existing["importance"]), importance)
                # 旧记录的过期时间可能已经失效（停在了过去），别让它传染给新记忆
                merged_expiry = _pick_expiry(existing["expires_at"], expires_at)
                self.conn().execute(
                    """UPDATE memories SET importance=?, confidence=?, updated_at=?,
                           expires_at=?, pinned=MAX(pinned, ?),
                           norm_key=?, deleted=0
                       WHERE id=?""",
                    (merged_importance, confidence, stamp, merged_expiry,
                     1 if pinned else 0, identity, existing["id"]),
                )
                self.conn().commit()
                return self.get_memory(int(existing["id"]))  # type: ignore[return-value]

            # 词汇相似不能证明是同一事实（喜欢/不喜欢、打算去/已经去）。
            # 只合并上方确定的指纹匹配，其余保留为独立记录，绝不覆盖原文。

            cur = self.conn().execute(
                """INSERT INTO memories(type, content, keywords, importance, confidence, source,
                       dedup_key, norm_key, created_at, updated_at, expires_at, pinned)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    mem_type,
                    content,
                    json.dumps(_keywords_of(content), ensure_ascii=False),
                    importance,
                    confidence,
                    source,
                    key,
                    identity,
                    stamp,
                    stamp,
                    expires_at,
                    1 if pinned else 0,
                ),
            )
            self.conn().commit()
        return self.get_memory(int(cur.lastrowid))  # type: ignore[return-value]

    def _find_similar_memory(self, mem_type: str, content: str, threshold: float = 0.72) -> dict | None:
        rows = self.conn().execute(
            "SELECT * FROM memories WHERE deleted=0 AND type=?", (mem_type,)
        ).fetchall()
        best, best_score = None, 0.0
        for row in rows:
            score = similarity(content, row["content"])
            if score > best_score:
                best, best_score = row, score
        if best is not None and best_score >= threshold:
            return dict(best)
        return None

    def get_memory(self, mem_id: int) -> dict | None:
        row = self.conn().execute("SELECT * FROM memories WHERE id=?", (mem_id,)).fetchone()
        return self._memory_row(row) if row else None

    def _memory_row(self, row) -> dict:
        result = dict(row)
        evidence = self.conn().execute(
            "SELECT message_id, evidence, observed_at, event_status FROM memory_evidence "
            "WHERE memory_id=? ORDER BY id DESC LIMIT 1", (result["id"],)
        ).fetchone()
        if evidence:
            result.update(dict(evidence))
        return result

    def attach_memory_evidence(self, mem_id: int, message_id: int,
                               evidence: str, event_status: str = "") -> None:
        """只接受真实用户消息中的原文；测试、模型回复不能成为事实依据。"""
        message = self.get_message(message_id)
        if (not message or message["role"] != "user"
                or message["source"] in {"test", "benchmark", "diagnostic", "shared_story"}
                or not evidence or evidence not in message["content"]):
            raise ValueError("记忆依据必须来自用户消息原文")
        with self._write_lock:
            self.conn().execute(
                "INSERT OR IGNORE INTO memory_evidence "
                "(memory_id, message_id, evidence, observed_at, event_status) VALUES(?,?,?,?,?)",
                (mem_id, message_id, evidence, message["created_at"], event_status),
            )
            self.conn().commit()

    def quoted_memory(self, message_id: int, evidence: str, mem_type: str) -> dict | None:
        """同一消息中本地已完整保存的原话，无需再存一份模型改写。"""
        from .util_text import normalize
        rows = self.conn().execute(
            "SELECT m.*, e.evidence FROM memories m JOIN memory_evidence e ON m.id=e.memory_id "
            "WHERE e.message_id=? AND m.type=? AND m.deleted=0", (message_id, mem_type)
        ).fetchall()
        for row in rows:
            if (normalize(row["evidence"]) == normalize(evidence)
                    and normalize(row["content"]) == normalize(row["evidence"])):
                return self.get_memory(row["id"])
        return None

    def list_memories(
        self,
        mem_type: str | None = None,
        include_expired: bool = False,
        limit: int = 500,
    ) -> list[dict]:
        sql = "SELECT * FROM memories WHERE deleted=0"
        params: list[Any] = []
        if mem_type:
            sql += " AND type=?"
            params.append(mem_type)
        if not include_expired:
            sql += " AND (expires_at IS NULL OR expires_at > ?)"
            params.append(iso())
        sql += " ORDER BY pinned DESC, importance DESC, updated_at DESC LIMIT ?"
        params.append(limit)
        rows = self.conn().execute(sql, params).fetchall()
        return [self._memory_row(r) for r in rows]

    def candidates_for_recall(self, limit: int = 300) -> list[dict]:
        rows = self.conn().execute(
            """SELECT * FROM memories WHERE deleted=0
               AND (expires_at IS NULL OR expires_at > ?)
               ORDER BY updated_at DESC LIMIT ?""",
            (iso(), limit),
        ).fetchall()
        return [self._memory_row(r) for r in rows]

    def touch_memories(self, ids: Iterable[int]) -> None:
        ids = [int(i) for i in ids]
        if not ids:
            return
        stamp = iso()
        with self._write_lock:
            for mem_id in ids:
                self.conn().execute(
                    "UPDATE memories SET last_used_at=?, use_count=use_count+1 WHERE id=?",
                    (stamp, mem_id),
                )
            self.conn().commit()

    def delete_memory(self, mem_id: int, hard: bool = False) -> bool:
        with self._write_lock:
            if hard:
                cur = self.conn().execute("DELETE FROM memories WHERE id=?", (mem_id,))
            else:
                cur = self.conn().execute(
                    "UPDATE memories SET deleted=1, updated_at=? WHERE id=?", (iso(), mem_id)
                )
            self.conn().commit()
        return bool(cur.rowcount)

    def purge_expired_memories(self, retention_days: int = 0) -> int:
        stamp = iso()
        cutoff = None
        if retention_days > 0:
            cutoff = iso(now() - timedelta(days=retention_days))
        with self._write_lock:
            cur = self.conn().execute(
                "DELETE FROM memories WHERE deleted=1 AND updated_at < ?",
                (cutoff or stamp,),
            )
            self.conn().commit()
        return int(cur.rowcount or 0)

    # -- 提醒 -----------------------------------------------------------
    def add_reminder(self, title: str, due_at: str, detail: str = "", repeat: str = "none") -> dict:
        stamp = iso()
        with self._write_lock:
            cur = self.conn().execute(
                """INSERT INTO reminders(title, detail, due_at, repeat, created_at, updated_at)
                   VALUES(?,?,?,?,?,?)""",
                (title.strip(), detail.strip(), due_at, repeat, stamp, stamp),
            )
            self.conn().commit()
        return self.get_reminder(int(cur.lastrowid))  # type: ignore[return-value]

    def get_reminder(self, reminder_id: int) -> dict | None:
        row = self.conn().execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
        return dict(row) if row else None

    def list_reminders(self, include_done: bool = True, limit: int = 200) -> list[dict]:
        sql = "SELECT * FROM reminders"
        if not include_done:
            sql += " WHERE acknowledged=0"
        sql += " ORDER BY due_at LIMIT ?"
        rows = self.conn().execute(sql, (limit,)).fetchall()
        return [dict(r) for r in rows]

    def due_reminders(self, window_minutes: int) -> list[dict]:
        until = iso(now() + timedelta(minutes=max(1, window_minutes)))
        rows = self.conn().execute(
            """SELECT * FROM reminders WHERE acknowledged=0 AND notified=0 AND due_at<=?
               ORDER BY due_at""",
            (until,),
        ).fetchall()
        return [dict(r) for r in rows]

    def mark_reminder_notified(self, reminder_id: int) -> None:
        with self._write_lock:
            self.conn().execute(
                "UPDATE reminders SET notified=1, updated_at=? WHERE id=?",
                (iso(), reminder_id),
            )
            self.conn().commit()

    def acknowledge_reminder(self, reminder_id: int) -> bool:
        with self._write_lock:
            cur = self.conn().execute(
                "UPDATE reminders SET acknowledged=1, notified=1, updated_at=? WHERE id=?",
                (iso(), reminder_id),
            )
            self.conn().commit()
        return bool(cur.rowcount)

    def delete_reminder(self, reminder_id: int) -> bool:
        with self._write_lock:
            cur = self.conn().execute("DELETE FROM reminders WHERE id=?", (reminder_id,))
            self.conn().commit()
        return bool(cur.rowcount)

    # -- 主动联系 -------------------------------------------------------
    def log_proactive(self, reason: str, content: str, message_id: int | None) -> None:
        with self._write_lock:
            self.conn().execute(
                "INSERT INTO proactive_log(reason, message_id, content, created_at) VALUES(?,?,?,?)",
                (reason, message_id, content, iso()),
            )
            self.conn().commit()

    def proactive_count_today(self) -> int:
        start = now().replace(hour=0, minute=0, second=0, microsecond=0)
        row = self.conn().execute(
            "SELECT COUNT(*) AS c FROM proactive_log WHERE created_at>=?", (iso(start),)
        ).fetchone()
        return int(row["c"])

    def proactive_count_hour(self) -> int:
        """最近 60 分钟内的主动消息数。

        踩过的坑：原来算的是"从本小时整点起"，而不是真正的滚动 60 分钟。
        结果跨小时会漏算上一小时发过的消息 —— 例如 09:50 和 10:10 各发一条，
        到 10:15 时只统计到 10:10 那条，于是**同一小时内可能连发三四条**，
        本该最多两条。上限形同虚设。
        """
        start = now() - timedelta(hours=1)
        row = self.conn().execute(
            "SELECT COUNT(*) AS c FROM proactive_log WHERE created_at>=?", (iso(start),)
        ).fetchone()
        return int(row["c"])

    def last_proactive(self) -> dict | None:
        row = self.conn().execute(
            "SELECT * FROM proactive_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        return dict(row) if row else None

    def proactive_since(self, moment: str) -> int:
        row = self.conn().execute(
            "SELECT COUNT(*) AS c FROM proactive_log WHERE created_at>=?", (moment,)
        ).fetchone()
        return int(row["c"])

    # -- 键值 -----------------------------------------------------------
    def get_state(self, key: str, default: Any = None) -> Any:
        row = self.conn().execute("SELECT value FROM kv WHERE key=?", (key,)).fetchone()
        if not row:
            return default
        try:
            return json.loads(row["value"])
        except json.JSONDecodeError:
            return default

    def set_state(self, key: str, value: Any) -> None:
        with self._write_lock:
            self.conn().execute(
                """INSERT INTO kv(key, value, updated_at) VALUES(?,?,?)
                   ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at""",
                (key, json.dumps(value, ensure_ascii=False), iso()),
            )
            self.conn().commit()

    # -- 统计 -----------------------------------------------------------
    def stats(self) -> dict:
        return {
            "messages": self.count_messages(),
            "user_messages": self.count_messages("user"),
            "assistant_messages": self.count_messages("assistant"),
            "memories": len(self.list_memories(limit=10000)),
            "reminders": len(self.list_reminders(include_done=False)),
            "days_together": self.message_days(),
            "proactive_today": self.proactive_count_today(),
            "last_message_at": (self.last_message() or {}).get("created_at"),
            "last_user_message_at": (self.last_message("user") or {}).get("created_at"),
        }

    def export_all(self) -> dict:
        return {
            "exported_at": iso(),
            "stats": self.stats(),
            "messages": self.recent_messages(limit=10000),
            "memories": self.list_memories(include_expired=True),
            "reminders": self.list_reminders(),
        }

    def memory_view(self, mem: dict) -> dict:
        out = dict(mem)
        for field in ("created_at", "updated_at", "last_used_at", "expires_at"):
            if out.get(field):
                out[field + "_local"] = as_local_text(parse_iso(out[field]))
        return out


def _pick_expiry(existing: str | None, incoming: str | None) -> str | None:
    """合并两条记忆时选一个更靠谱的过期时间。

    规则：过期的旧值不能覆盖有效的新值；都没有就用新值（可能是 None）。
    """
    existing_dt = parse_iso(existing)
    incoming_dt = parse_iso(incoming)
    still_valid = existing_dt is not None and existing_dt > now()
    if still_valid:
        if incoming_dt and incoming_dt > existing_dt:
            return incoming
        return existing
    if incoming_dt and incoming_dt > now():
        return incoming
    return incoming


def _keywords_of(content: str) -> list[str]:
    from .util_text import keywords

    return keywords(content)


__all__ = ["Store", "MEMORY_TYPES"]
