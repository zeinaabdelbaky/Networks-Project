"""All persistence (Student B). SQLite gives ACID durability with zero setup.

Every SQL statement in the project lives in this file, so the networking code
never contains SQL and the database can be tested on its own (tests/test_db.py).
"""
import sqlite3, time, secrets

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
  salt TEXT NOT NULL, pw_hash TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  token TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id));
CREATE TABLE IF NOT EXISTS rooms(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL);  -- 'dm' | 'group'
CREATE TABLE IF NOT EXISTS members(
  room_id INTEGER NOT NULL REFERENCES rooms(id),
  user_id INTEGER NOT NULL REFERENCES users(id),
  PRIMARY KEY(room_id, user_id));
CREATE TABLE IF NOT EXISTS messages(
  id INTEGER PRIMARY KEY AUTOINCREMENT,          -- global total order
  room_id INTEGER NOT NULL, sender_id INTEGER NOT NULL,
  cid TEXT NOT NULL, body TEXT NOT NULL, ts REAL NOT NULL,
  UNIQUE(sender_id, cid));                       -- idempotency => no duplicates
"""


class DB:
    def __init__(self, path="chat.db"):
        # check_same_thread=False: we only touch it from the event-loop thread anyway.
        self.c = sqlite3.connect(path, check_same_thread=False)
        self.c.row_factory = sqlite3.Row
        self.c.execute("PRAGMA journal_mode=WAL")      # readers don't block the writer
        self.c.execute("PRAGMA synchronous=NORMAL")
        self.c.executescript(SCHEMA)

    # ---- users / sessions ----
    def create_user(self, username, salt_hex, pw_hash):
        """Returns the new user id, or None if the username already exists."""
        try:
            cur = self.c.execute("INSERT INTO users(username,salt,pw_hash) VALUES(?,?,?)",
                                 (username, salt_hex, pw_hash))
            self.c.commit()
            return cur.lastrowid
        except sqlite3.IntegrityError:
            return None

    def get_user(self, username):
        return self.c.execute("SELECT * FROM users WHERE username=?", (username,)).fetchone()

    def new_session(self, uid):
        token = secrets.token_urlsafe(24)
        self.c.execute("INSERT INTO sessions VALUES(?,?)", (token, uid))
        self.c.commit()
        return token

    def user_by_token(self, token):
        r = self.c.execute("SELECT u.id,u.username FROM sessions s JOIN users u ON u.id=s.user_id "
                           "WHERE s.token=?", (token,)).fetchone()
        return dict(r) if r else None
