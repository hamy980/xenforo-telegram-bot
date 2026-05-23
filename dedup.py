import sqlite3
import time


class DedupTracker:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._conn: sqlite3.Connection | None = None

    def init_db(self):
        self._conn = sqlite3.connect(self.db_path)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("""
            CREATE TABLE IF NOT EXISTS sent_items (
                content_id TEXT PRIMARY KEY,
                content_type TEXT NOT NULL,
                sent_at TIMESTAMP NOT NULL,
                telegram_message_id INTEGER
            )
        """)
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_content_id ON sent_items(content_id)"
        )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_sent_at ON sent_items(sent_at)"
        )
        self._conn.commit()

    def _get_conn(self) -> sqlite3.Connection:
        if self._conn is None:
            self.init_db()
        assert self._conn is not None
        return self._conn

    def is_already_sent(self, content_id: str) -> bool:
        conn = self._get_conn()
        cur = conn.execute(
            "SELECT 1 FROM sent_items WHERE content_id = ?", (content_id,)
        )
        return cur.fetchone() is not None

    def mark_sent(self, content_id: str, content_type: str, telegram_message_id: int | None = None):
        conn = self._get_conn()
        conn.execute(
            "INSERT OR IGNORE INTO sent_items (content_id, content_type, sent_at, telegram_message_id) "
            "VALUES (?, ?, ?, ?)",
            (content_id, content_type, int(time.time()), telegram_message_id),
        )
        conn.commit()

    def cleanup_old_records(self, days: int = 30):
        cutoff = int(time.time()) - days * 86400
        conn = self._get_conn()
        conn.execute("DELETE FROM sent_items WHERE sent_at < ?", (cutoff,))
        conn.commit()

    def get_last_sent(self, content_type: str = "thread", limit: int = 5) -> list[dict]:
        conn = self._get_conn()
        cur = conn.execute(
            "SELECT content_id, content_type, sent_at, telegram_message_id "
            "FROM sent_items WHERE content_type = ? ORDER BY sent_at DESC LIMIT ?",
            (content_type, limit),
        )
        return [
            {
                "content_id": row[0],
                "content_type": row[1],
                "sent_at": row[2],
                "telegram_message_id": row[3],
            }
            for row in cur.fetchall()
        ]

    def close(self):
        if self._conn:
            self._conn.close()
            self._conn = None