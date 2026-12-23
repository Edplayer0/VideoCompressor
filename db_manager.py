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
            self.conn.commit()
        finally:
            cursor.close()

    def _get_user(self, chat_id: str):
        cursor = self.conn.cursor()
        try:
            cursor.execute("SELECT chat_id, role FROM users WHERE chat_id = ?", (chat_id,))
            return cursor.fetchone()
        finally:
            cursor.close()

    def verify_id(self, chat_id: str) -> bool:
        return self._get_user(chat_id) is not None

    def verify_admin(self, chat_id: str) -> bool:
        row = self._get_user(chat_id)
        return row is not None and row[1] == "admin"

    def add_user(self, chat_id: int, role: str = "user") -> bool:
        if role not in ("admin", "user"):
            raise ValueError("Invalid role")
        cursor = self.conn.cursor()
        try:
            cursor.execute(
                "INSERT OR IGNORE INTO users (chat_id, role) VALUES (?, ?)",
                (chat_id, role),
            )
            self.conn.commit()
            return cursor.rowcount > 0
        finally:
            cursor.close()

    def add_admin(self, chat_id: int) -> bool:
        existing = self._get_user(chat_id)
        if existing is not None and existing[1] == "admin":
            return False
        cursor = self.conn.cursor()
        try:
            if existing is not None:
                cursor.execute("UPDATE users SET role = 'admin' WHERE chat_id = ?", (chat_id,))
            else:
                cursor.execute(
                    "INSERT INTO users (chat_id, role) VALUES (?, 'admin')",
                    (chat_id,),
                )
            self.conn.commit()
            return True
        finally:
            cursor.close()

    def record_access_request(self, chat_id: int, username=None):
        cursor = self.conn.cursor()
        try:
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
