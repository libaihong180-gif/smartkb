"""SQLite 持久化层：知识库 / 文档 / 切片 / 问答会话。

设计要点：
- 只用标准库 sqlite3，零外部依赖；
- 所有写操作走事务，删除知识库时级联清理，避免孤儿数据；
- 检索索引（BM25 统计、TF-IDF）在内存中构建，DB 只存原文与元数据，
  这样换检索算法不用迁移表结构。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Iterable

from . import config

_write_lock = threading.RLock()


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(str(config.DB_PATH), timeout=30, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


@contextmanager
def tx():
    with _write_lock:
        conn = connect()
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()


def init_db() -> None:
    with tx() as c:
        c.executescript(
            """
            CREATE TABLE IF NOT EXISTS kb (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                description TEXT DEFAULT '',
                icon TEXT DEFAULT '📚',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS doc (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kb_id INTEGER NOT NULL REFERENCES kb(id) ON DELETE CASCADE,
                filename TEXT NOT NULL,
                content TEXT NOT NULL,
                size INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS chunk (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kb_id INTEGER NOT NULL REFERENCES kb(id) ON DELETE CASCADE,
                doc_id INTEGER NOT NULL REFERENCES doc(id) ON DELETE CASCADE,
                seq INTEGER NOT NULL,
                content TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_chunk_kb ON chunk(kb_id);
            CREATE INDEX IF NOT EXISTS idx_doc_kb ON doc(kb_id);
            CREATE TABLE IF NOT EXISTS session (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kb_id INTEGER,
                title TEXT DEFAULT '新对话',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS message (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id INTEGER NOT NULL REFERENCES session(id) ON DELETE CASCADE,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                sources TEXT DEFAULT '[]',
                created_at TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_msg_session ON message(session_id);
            CREATE TABLE IF NOT EXISTS query_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                kb_id INTEGER,
                query TEXT NOT NULL,
                hit_count INTEGER DEFAULT 0,
                top_score REAL DEFAULT 0,
                latency_ms INTEGER DEFAULT 0,
                created_at TEXT NOT NULL
            );
            """
        )


# ---------- 知识库 ----------

def list_kbs() -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            """SELECT k.*,
                      (SELECT COUNT(*) FROM doc d WHERE d.kb_id=k.id) AS doc_count,
                      (SELECT COUNT(*) FROM chunk ch WHERE ch.kb_id=k.id) AS chunk_count
               FROM kb k ORDER BY k.id"""
        ).fetchall()
    return [dict(r) for r in rows]


def create_kb(name: str, description: str = "", icon: str = "📚") -> dict[str, Any]:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO kb(name, description, icon, created_at) VALUES(?,?,?,?)",
            (name, description, icon, _now()),
        )
        kid = cur.lastrowid
    return get_kb(kid)


def get_kb(kid: int) -> dict[str, Any] | None:
    with connect() as c:
        row = c.execute("SELECT * FROM kb WHERE id=?", (kid,)).fetchone()
    return dict(row) if row else None


def delete_kb(kid: int) -> bool:
    with tx() as c:
        cur = c.execute("DELETE FROM kb WHERE id=?", (kid,))
        return cur.rowcount > 0


# ---------- 文档 ----------

def list_docs(kid: int | None = None) -> list[dict[str, Any]]:
    sql = """SELECT d.*, (SELECT COUNT(*) FROM chunk c WHERE c.doc_id=d.id) AS chunk_count
             FROM doc d"""
    args: tuple = ()
    if kid is not None:
        sql += " WHERE d.kb_id=?"
        args = (kid,)
    sql += " ORDER BY d.id DESC"
    with connect() as c:
        rows = c.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


def add_document(kid: int, filename: str, content: str, chunks: Iterable[str]) -> int:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO doc(kb_id, filename, content, size, created_at) VALUES(?,?,?,?,?)",
            (kid, filename, content, len(content.encode("utf-8")), _now()),
        )
        doc_id = cur.lastrowid
        c.executemany(
            "INSERT INTO chunk(kb_id, doc_id, seq, content) VALUES(?,?,?,?)",
            [(kid, doc_id, i, t) for i, t in enumerate(chunks)],
        )
    return doc_id


def delete_document(doc_id: int) -> bool:
    with tx() as c:
        cur = c.execute("DELETE FROM doc WHERE id=?", (doc_id,))
        return cur.rowcount > 0


def all_chunks(kid: int | None = None) -> list[dict[str, Any]]:
    sql = """SELECT c.*, d.filename FROM chunk c JOIN doc d ON d.id=c.doc_id"""
    args: tuple = ()
    if kid is not None:
        sql += " WHERE c.kb_id=?"
        args = (kid,)
    with connect() as c:
        rows = c.execute(sql, args).fetchall()
    return [dict(r) for r in rows]


# ---------- 会话 / 消息 ----------

def list_sessions(limit: int = 30) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            """SELECT s.*, (SELECT COUNT(*) FROM message m WHERE m.session_id=s.id) AS msg_count
               FROM session s ORDER BY s.id DESC LIMIT ?""",
            (limit,),
        ).fetchall()
    return [dict(r) for r in rows]


def create_session(kid: int | None, title: str = "新对话") -> int:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO session(kb_id, title, created_at) VALUES(?,?,?)",
            (kid, title, _now()),
        )
        return cur.lastrowid


def delete_session(sid: int) -> bool:
    with tx() as c:
        return c.execute("DELETE FROM session WHERE id=?", (sid,)).rowcount > 0


def rename_session(sid: int, title: str) -> None:
    with tx() as c:
        c.execute("UPDATE session SET title=? WHERE id=?", (title, sid))


def list_messages(sid: int) -> list[dict[str, Any]]:
    with connect() as c:
        rows = c.execute(
            "SELECT * FROM message WHERE session_id=? ORDER BY id", (sid,)
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["sources"] = json.loads(d.get("sources") or "[]")
        out.append(d)
    return out


def add_message(sid: int, role: str, content: str, sources: list | None = None) -> int:
    with tx() as c:
        cur = c.execute(
            "INSERT INTO message(session_id, role, content, sources, created_at) VALUES(?,?,?,?,?)",
            (sid, role, content, json.dumps(sources or [], ensure_ascii=False), _now()),
        )
        return cur.lastrowid


# ---------- 日志 / 统计 ----------

def log_query(kid: int | None, query: str, hit: int, top: float, ms: int) -> None:
    with tx() as c:
        c.execute(
            """INSERT INTO query_log(kb_id, query, hit_count, top_score, latency_ms, created_at)
               VALUES(?,?,?,?,?,?)""",
            (kid, query, hit, top, ms, _now()),
        )


def stats() -> dict[str, Any]:
    with connect() as c:
        def one(sql: str, args: tuple = ()) -> int:
            return int(c.execute(sql, args).fetchone()[0] or 0)

        total_chars = int(
            c.execute("SELECT COALESCE(SUM(size),0) FROM doc").fetchone()[0] or 0
        )
        avg_latency = c.execute(
            "SELECT COALESCE(AVG(latency_ms),0) FROM query_log"
        ).fetchone()[0] or 0
        return {
            "kb_count": one("SELECT COUNT(*) FROM kb"),
            "doc_count": one("SELECT COUNT(*) FROM doc"),
            "chunk_count": one("SELECT COUNT(*) FROM chunk"),
            "session_count": one("SELECT COUNT(*) FROM session"),
            "query_count": one("SELECT COUNT(*) FROM query_log"),
            "total_size": total_chars,
            "avg_latency_ms": round(float(avg_latency), 1),
            "recent_queries": [
                dict(r)
                for r in c.execute(
                    "SELECT query, hit_count, top_score, latency_ms, created_at "
                    "FROM query_log ORDER BY id DESC LIMIT 8"
                ).fetchall()
            ],
        }
