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
