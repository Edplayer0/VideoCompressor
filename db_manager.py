import sqlite3

DATABASE = "users.db"

class DatabaseManager:
    def __init__(self):
        self.conn = sqlite3.connect(DATABASE, check_same_thread=False)
        self._ensure_tables()

    def _ensure_tables(self):
        cursor = self.conn.cursor()
        try:
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL UNIQUE,
                    role TEXT NOT NULL CHECK (role IN ('admin', 'user')) DEFAULT 'user',
                    date TEXT NOT NULL DEFAULT (datetime('now')),
                    expires_at TEXT,
                    expiry_notified INTEGER NOT NULL DEFAULT 0,
                    username TEXT
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS access_requests (
                    chat_id INTEGER PRIMARY KEY,
                    username TEXT,
                    date TEXT NOT NULL DEFAULT (datetime('now'))
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
            """)
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS jobs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    chat_id INTEGER NOT NULL,
                    video_url TEXT NOT NULL,
                    scale TEXT NOT NULL,
                    subtitles TEXT NOT NULL,
                    subtitle_file_id TEXT,
                    message_id INTEGER,
                    status TEXT NOT NULL CHECK (
                        status IN ('queued', 'dispatching', 'running', 'done', 'failed', 'cancelled')
                    ) DEFAULT 'queued',
                    created_at TEXT NOT NULL DEFAULT (datetime('now')),
                    dispatched_at TEXT,
                    finished_at TEXT,
                    github_run_id INTEGER,
                    error TEXT
                )
            """)
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_chat_status "
                "ON jobs (chat_id, status, id)"
            )
            cursor.execute(
                "CREATE INDEX IF NOT EXISTS idx_jobs_status ON jobs (status)"
            )

            cursor.execute("PRAGMA table_info(users)")
            columns = {row[1] for row in cursor.fetchall()}
            if "expires_at" not in columns:
                cursor.execute("ALTER TABLE users ADD COLUMN expires_at TEXT")
                cursor.execute(
                    "UPDATE users SET expires_at = datetime('now', '+30 days') "
                    "WHERE role = 'user' AND expires_at IS NULL"
                )
            if "expiry_notified" not in columns:
                cursor.execute(
                    "ALTER TABLE users ADD COLUMN expiry_notified INTEGER NOT NULL DEFAULT 0"
                )
            if "username" not in columns:
                cursor.execute("ALTER TABLE users ADD COLUMN username TEXT")

            self.conn.commit()
        finally:
            cursor.close()

    def _get_user(self, chat_id: str):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT chat_id, role, expires_at, username FROM users WHERE chat_id = ?",
                (chat_id,),
            )
            return cursor.fetchone()
        finally:
            cursor.close()

    def get_user(self, chat_id: int):
        return self._get_user(chat_id)

    def delete_user(self, chat_id: int) -> bool:
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "DELETE FROM users WHERE chat_id = ? AND role = 'user'",
                (chat_id,),
            )
            self.conn.commit()
            return cursor.rowcount > 0
        finally:
            cursor.close()

    def verify_id(self, chat_id: str) -> bool:
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT 1 FROM users WHERE chat_id = ? AND "
                "(role = 'admin' OR (expires_at IS NOT NULL AND expires_at > datetime('now')))",
                (chat_id,),
            )
            return cursor.fetchone() is not None
        finally:
            cursor.close()

    def verify_admin(self, chat_id: str) -> bool:
        row = self._get_user(chat_id)
        return row is not None and row[1] == "admin"

    def update_username(self, chat_id: int, username: str):
        if not username:
            return
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE users SET username = ? "
                "WHERE chat_id = ? AND (username IS NULL OR username != ?)",
                (username, chat_id, username),
            )
            if cursor.rowcount > 0:
                self.conn.commit()
        finally:
            cursor.close()

    def add_user(self, chat_id: int, days: int, username=None):
        if (
            not isinstance(days, int)
            or isinstance(days, bool)
            or not 0 < days <= 36500
        ):
            raise ValueError("Invalid days")
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT role, expires_at, "
                "CASE WHEN expires_at IS NOT NULL AND expires_at > datetime('now') "
                "THEN 1 ELSE 0 END "
                "FROM users WHERE chat_id = ?",
                (chat_id,),
            )
            row = cursor.fetchone()
            delta = f"+{days} days"
            if row is None:
                cursor.execute(
                    "INSERT INTO users (chat_id, role, expires_at, expiry_notified, username) "
                    "VALUES (?, 'user', datetime('now', ?), 0, ?)",
                    (chat_id, delta, username),
                )
                status = "added"
            elif row[0] == "admin":
                return "admin", row[1] or ""
            elif row[2]:
                cursor.execute(
                    "UPDATE users SET expires_at = datetime(expires_at, ?), "
                    "expiry_notified = 0, username = COALESCE(?, username) "
                    "WHERE chat_id = ?",
                    (delta, username, chat_id),
                )
                status = "extended"
            else:
                cursor.execute(
                    "UPDATE users SET expires_at = datetime('now', ?), "
                    "expiry_notified = 0, username = COALESCE(?, username) "
                    "WHERE chat_id = ?",
                    (delta, username, chat_id),
                )
                status = "activated"
            self.conn.commit()
            cursor.execute("SELECT expires_at FROM users WHERE chat_id = ?", (chat_id,))
            expires_at = cursor.fetchone()[0]
            return status, expires_at
        finally:
            cursor.close()

    def add_admin(self, chat_id: int, username=None) -> bool:
        existing = self._get_user(chat_id)
        if existing is not None and existing[1] == "admin":
            return False
        cursor = self.conn.cursor()
        try:
            if existing is not None:
                cursor.execute(
                    "UPDATE users SET role = 'admin', expires_at = NULL, "
                    "expiry_notified = 0, username = COALESCE(?, username) "
                    "WHERE chat_id = ?",
                    (username, chat_id),
                )
            else:
                cursor.execute(
                    "INSERT INTO users (chat_id, role, expires_at, expiry_notified, username) "
                    "VALUES (?, 'admin', NULL, 0, ?)",
                    (chat_id, username),
                )
            self.conn.commit()
            return True
        finally:
            cursor.close()

    def find_user_by_username(self, username: str):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT chat_id, role, expires_at, username FROM users "
                "WHERE LOWER(username) = ? ORDER BY id DESC LIMIT 1",
                (username.lower(),),
            )
            return cursor.fetchone()
        finally:
            cursor.close()

    def record_access_request(self, chat_id: int, username=None):
        cursor = self.conn.cursor()
        try:
            if username:
                cursor.execute(
                    "UPDATE users SET username = NULL "
                    "WHERE LOWER(username) = ? AND chat_id != ?",
                    (username.lower(), chat_id),
                )
            cursor.execute(
                "INSERT OR REPLACE INTO access_requests (chat_id, username) VALUES (?, ?)",
                (chat_id, username),
            )
            self.conn.commit()
        finally:
            cursor.close()

    def find_access_request(self, username: str):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT chat_id, username FROM access_requests "
                "WHERE LOWER(username) = ? ORDER BY date DESC LIMIT 1",
                (username.lower(),),
            )
            return cursor.fetchone()
        finally:
            cursor.close()

    def delete_access_request(self, chat_id: int):
        cursor = self.conn.cursor()
        try:
            cursor.execute("DELETE FROM access_requests WHERE chat_id = ?", (chat_id,))
            self.conn.commit()
        finally:
            cursor.close()

    def get_expired_users_to_notify(self):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT chat_id FROM users WHERE role = 'user' "
                "AND expires_at IS NOT NULL AND expires_at <= datetime('now') "
                "AND expiry_notified = 0"
            )
            return [row[0] for row in cursor.fetchall()]
        finally:
            cursor.close()

    def mark_expiry_notified(self, chat_id: int):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE users SET expiry_notified = 1 WHERE chat_id = ?",
                (chat_id,),
            )
            self.conn.commit()
        finally:
            cursor.close()

    JOB_SELECT = (
        "id, chat_id, video_url, scale, subtitles, subtitle_file_id, message_id, "
        "status, created_at, dispatched_at, finished_at, github_run_id, error"
    )
    JOB_KEYS = (
        "id",
        "chat_id",
        "video_url",
        "scale",
        "subtitles",
        "subtitle_file_id",
        "message_id",
        "status",
        "created_at",
        "dispatched_at",
        "finished_at",
        "github_run_id",
        "error",
    )

    @staticmethod
    def _job_from_row(row):
        if row is None:
            return None
        return dict(zip(DatabaseManager.JOB_KEYS, row))

    def create_job(
        self,
        chat_id: int,
        video_url: str,
        scale: str,
        subtitles: str,
        subtitle_file_id=None,
        message_id=None,
    ) -> int:
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO jobs (chat_id, video_url, scale, subtitles, "
                "subtitle_file_id, message_id, status) "
                "VALUES (?, ?, ?, ?, ?, ?, 'queued')",
                (chat_id, video_url, scale, subtitles, subtitle_file_id, message_id),
            )
            self.conn.commit()
            return cursor.lastrowid
        finally:
            cursor.close()

    def get_job(self, job_id: int):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                f"SELECT {self.JOB_SELECT} FROM jobs WHERE id = ?",
                (job_id,),
            )
            return self._job_from_row(cursor.fetchone())
        finally:
            cursor.close()

    def has_active_job_for_chat(self, chat_id: int) -> bool:
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT 1 FROM jobs WHERE chat_id = ? "
                "AND status IN ('dispatching', 'running') LIMIT 1",
                (chat_id,),
            )
            return cursor.fetchone() is not None
        finally:
            cursor.close()

    def get_next_queued_job(self, chat_id: int):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                f"SELECT {self.JOB_SELECT} FROM jobs "
                "WHERE chat_id = ? AND status = 'queued' "
                "ORDER BY id LIMIT 1",
                (chat_id,),
            )
            return self._job_from_row(cursor.fetchone())
        finally:
            cursor.close()

    def get_queued_jobs_for_chat(self, chat_id: int):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                f"SELECT {self.JOB_SELECT} FROM jobs "
                "WHERE chat_id = ? AND status = 'queued' ORDER BY id",
                (chat_id,),
            )
            return [self._job_from_row(row) for row in cursor.fetchall()]
        finally:
            cursor.close()

    def count_queued_jobs(self, chat_id: int) -> int:
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT COUNT(*) FROM jobs WHERE chat_id = ? AND status = 'queued'",
                (chat_id,),
            )
            return cursor.fetchone()[0]
        finally:
            cursor.close()

    def get_chats_with_queued_jobs(self):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT DISTINCT chat_id FROM jobs "
                "WHERE status = 'queued' ORDER BY chat_id"
            )
            return [row[0] for row in cursor.fetchall()]
        finally:
            cursor.close()

    def get_active_jobs(self):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                f"SELECT {self.JOB_SELECT} FROM jobs "
                "WHERE status IN ('dispatching', 'running') ORDER BY id"
            )
            return [self._job_from_row(row) for row in cursor.fetchall()]
        finally:
            cursor.close()

    def has_active_or_queued_jobs(self) -> bool:
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "SELECT 1 FROM jobs "
                "WHERE status IN ('queued', 'dispatching', 'running') LIMIT 1"
            )
            return cursor.fetchone() is not None
        finally:
            cursor.close()

    def mark_job_dispatching(self, job_id: int):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE jobs SET status = 'dispatching', "
                "dispatched_at = datetime('now'), error = NULL WHERE id = ?",
                (job_id,),
            )
            self.conn.commit()
        finally:
            cursor.close()

    def mark_job_running(self, job_id: int, github_run_id=None):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE jobs SET status = 'running', "
                "dispatched_at = COALESCE(dispatched_at, datetime('now')), "
                "github_run_id = COALESCE(?, github_run_id) WHERE id = ?",
                (github_run_id, job_id),
            )
            self.conn.commit()
        finally:
            cursor.close()

    def set_job_github_run_id(self, job_id: int, github_run_id):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE jobs SET github_run_id = ? WHERE id = ?",
                (github_run_id, job_id),
            )
            self.conn.commit()
        finally:
            cursor.close()

    def cancel_queued_jobs_for_chat(self, chat_id: int):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                f"SELECT {self.JOB_SELECT} FROM jobs "
                "WHERE chat_id = ? AND status = 'queued' ORDER BY id",
                (chat_id,),
            )
            jobs = [self._job_from_row(row) for row in cursor.fetchall()]
            if jobs:
                cursor.execute(
                    "UPDATE jobs SET status = 'cancelled', "
                    "finished_at = datetime('now'), error = 'user kicked' "
                    "WHERE chat_id = ? AND status = 'queued'",
                    (chat_id,),
                )
                self.conn.commit()
            return jobs
        finally:
            cursor.close()

    def finish_job(
        self,
        job_id: int,
        status: str,
        error=None,
        github_run_id=None,
    ):
        if status not in ("done", "failed", "cancelled"):
            raise ValueError("Invalid job status")
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "UPDATE jobs SET status = ?, finished_at = datetime('now'), "
                "error = ?, github_run_id = COALESCE(?, github_run_id) WHERE id = ?",
                (status, error, github_run_id, job_id),
            )
            self.conn.commit()
        finally:
            cursor.close()

    def get_setting(self, key: str):
        cursor = self.conn.cursor()
        try:
            cursor.execute("SELECT value FROM settings WHERE key = ?", (key,))
            row = cursor.fetchone()
            return row[0] if row else None
        finally:
            cursor.close()

    def set_setting(self, key: str, value: str):
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)",
                (key, value),
            )
            self.conn.commit()
        finally:
            cursor.close()

    def delete_setting(self, key: str):
        cursor = self.conn.cursor()
        try:
            cursor.execute("DELETE FROM settings WHERE key = ?", (key,))
            self.conn.commit()
        finally:
            cursor.close()

    def close(self):
        self.conn.close()

db_manager = DatabaseManager()
